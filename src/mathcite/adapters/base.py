"""The adapter contract, and the one generic function that runs any adapter.

An adapter is a declaration plus three pure functions (no IO):

    build_request(query)         -> HttpRequest
    items(body)                  -> list                  the results, as the upstream gives them
    to_record(item, fetched_at)  -> SourceRecord | None   one of them; None leaves it out on purpose

Everything else (pacing, credentials, timeouts, caching, turning failures into
an UpstreamStatus) is done once, here and in http.py, for every upstream. So is
leaving out a single result that to_record cannot read: the others still count,
and the status says how many are missing.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from ..http import HttpRequest, HttpResponse, MissingCredential, Transport, at_address
from ..schema import ClaimStatus, SourceRecord, SourceType, UpstreamState, UpstreamStatus

if TYPE_CHECKING:
    from ..cache import Cache, Call

DAY = 24 * 3600.0
LAST_CALLS = 5  # how far back to look when an upstream fails
REST_AFTER = 2  # slow failures in a row, after which searches stop waiting for an upstream
REST_FOR = timedelta(minutes=10)  # and for how long, before it is asked again
SLOW_S = 5.0  # a failure that comes sooner costs no wait worth saving
DEFAULT_LIMIT = 3  # results per upstream; what 3 instead of 5 loses is in docs/design.md (默认条数)


class Query(BaseModel):
    """What the pipeline asks every upstream. Adapters ignore the parts they cannot use."""

    text: str
    limit: int = Field(DEFAULT_LIMIT, ge=1, le=20)
    tags: list[str] = Field(default_factory=list)
    accepted_only: bool = False
    formal_only: bool = False  # AI-result sources: only results the producer backs with Lean


@dataclass(frozen=True)
class Auth:
    """An API key read from the environment and sent as a query parameter."""

    env: str
    param: str
    required: bool = False


@dataclass(frozen=True)
class RateLimit:
    min_interval_s: float = 0.0
    per_day: int | None = None  # documented daily quota; None when unknown
    backoff_field: str | None = None  # body field asking us to wait N seconds

    def backoff_s(self, body: Any) -> float:
        if self.backoff_field and isinstance(body, dict):
            value = body.get(self.backoff_field)
            if isinstance(value, int | float):
                return float(value)
        return 0.0


class UpstreamFailure(Exception):
    """Raised by `items` when a body that came with a 2xx status says the upstream itself failed."""


def _rate_limited_by_status(response: HttpResponse) -> bool:
    return response.status == 429


@dataclass(frozen=True)
class Adapter:
    name: str
    summary: str  # one line, for lists
    docs_url: str
    covers: tuple[SourceType, ...]
    terms: str  # license of the content and terms of the service, as far as known
    build_request: Callable[[Query], HttpRequest] | None  # None for a local source
    items: Callable[[Any], list[Any]]
    to_record: Callable[[Any, datetime], SourceRecord | None]
    home: Path  # the adapter's directory
    timeout_s: float = 20.0
    rate_limit: RateLimit = RateLimit()
    auth: Auth | None = None
    is_rate_limited: Callable[[HttpResponse], bool] = _rate_limited_by_status
    read_quota: Callable[[Any], int | None] | None = None
    # What an answer says besides its results: how many there are in all, or why there are none.
    read_remark: Callable[[Any, Query], str | None] | None = None
    # An environment variable with the address of one's own copy, for a service people can run
    # themselves. Requests then go there, without the pace meant for the public one.
    url_env: str | None = None
    # What an agent should know before asking it or reading its answers, one fact each.
    notes: tuple[str, ...] = ()
    fixtures_subdir: str = ""
    # How long a cached answer is used without asking again. After that it is
    # only a fallback for when the upstream fails (cache.RESPONSE_MAX_AGE).
    cache_ttl_s: float = DAY
    # A local source answers from data shipped in the package instead of over HTTP.
    # It returns the same HttpResponse shape, with fetched_at = when the data was read
    # from its origin, so the rest of run_adapter treats both kinds alike.
    local_search: Callable[[Query], HttpResponse] | None = None

    def __post_init__(self) -> None:
        if (self.build_request is None) == (self.local_search is None):
            raise ValueError(f"{self.name}: set either build_request or local_search, not both")

    @property
    def is_local(self) -> bool:
        return self.local_search is not None

    @property
    def fixtures_dir(self) -> Path:
        return self.home / "fixtures" / self.fixtures_subdir


@dataclass
class AdapterResult:
    records: list[SourceRecord]
    status: UpstreamStatus


def _brief(body: Any) -> str:
    if isinstance(body, dict):
        for key in ("error_message", "detail", "message", "error"):
            if body.get(key):
                return str(body[key])[:200]
    return str(body)[:200]


def _problem(exc: Exception) -> str:
    if isinstance(exc, ValidationError):  # its own text runs over several lines, with a link
        first = exc.errors()[0]
        return f"{'.'.join(map(str, first['loc']))}: {first['msg']}"[:200]
    return f"{type(exc).__name__}: {exc}"[:200]


@dataclass
class _Outcome:
    """What one response amounts to: records, or the failure that stopped them."""

    records: list[SourceRecord] | None = None
    unreadable: list[str] = field(default_factory=list)  # what was wrong with each result left out
    remark: str | None = None
    state: UpstreamState = UpstreamState.ok
    detail: str | None = None
    quota: int | None = None


def _read(adapter: Adapter, response: HttpResponse, query: Query) -> _Outcome:
    """At most `query.limit` records: not every upstream can be told how many to send."""
    quota = None
    if adapter.read_quota is not None:
        try:
            quota = adapter.read_quota(response.body)
        except Exception:  # a quota field is a nicety, never a reason to fail
            quota = None
    if adapter.is_rate_limited(response):
        return _Outcome(state=UpstreamState.rate_limited, detail=_brief(response.body), quota=quota)
    if not 200 <= response.status < 300:
        return _Outcome(
            state=UpstreamState.error, detail=f"HTTP {response.status}: {_brief(response.body)}", quota=quota
        )

    def unexpected(problem: str) -> _Outcome:  # the upstream changed its response shape
        return _Outcome(
            state=UpstreamState.error, detail=f"unexpected response shape ({problem})", quota=quota
        )

    try:
        items = list(adapter.items(response.body))
    except UpstreamFailure as exc:
        return _Outcome(state=UpstreamState.error, detail=str(exc)[:200], quota=quota)
    except Exception as exc:
        return unexpected(_problem(exc))
    records, unreadable = [], []
    for item in items:
        if len(records) == query.limit:
            break
        try:
            record = adapter.to_record(item, response.fetched_at)
        except Exception as exc:
            unreadable.append(_problem(exc))
            continue
        if record is not None:
            records.append(record)
    if unreadable and not records:
        return unexpected(unreadable[0])
    remark = None
    if adapter.read_remark is not None:
        try:
            remark = adapter.read_remark(response.body, query)
        except Exception:  # like a quota: never a reason to fail
            remark = None
    return _Outcome(records=records, unreadable=unreadable, remark=remark, quota=quota)


def _filter_records(records: list[SourceRecord], query: Query) -> list[SourceRecord]:
    """`formal_only` is about AI-produced results; papers and Mathlib are not filtered by it."""
    if not query.formal_only:
        return records
    return [r for r in records if r.ai_origin is None or r.ai_origin.claim_status == ClaimStatus.formal]


def _failing(calls: list[Call]) -> str | None:
    """Whether the latest failure is one of several (`calls` is newest first)."""
    last = calls[:LAST_CALLS]
    failed = sum(call.state != UpstreamState.ok for call in last)
    return f"{failed} of its last {len(last)} calls failed" if failed > 1 else None


def resting(adapter: Adapter, cache: Cache) -> str | None:
    """Why a search that asks others too should not wait for this one now, or None.

    Only slow failures count. A quick one costs nothing to run into again, and can be about the
    query and not the service, like a pattern Loogle cannot read.
    """
    last = cache.get_calls(adapter.name)[:REST_AFTER]
    waits = [c.latency_ms / 1000 for c in last if c.state != UpstreamState.ok and c.latency_ms is not None]
    if len(waits) < REST_AFTER or min(waits) < SLOW_S:
        return None
    until = last[0].called_at + REST_FOR
    if cache.now() >= until:
        return None
    return (
        f"not asked: its last {REST_AFTER} calls failed after {' and '.join(f'{w:.0f} s' for w in reversed(waits))}; "
        f"it is asked again after {until.astimezone(UTC):%H:%M} UTC, or now by a search that asks only it"
    )


async def run_adapter(
    adapter: Adapter, query: Query, transport: Transport, cache: Cache | None = None, skip: str | None = None
) -> AdapterResult:
    """Run one upstream. Its failures come back as data in `status`, never as exceptions.

    With a cache: a fresh cached answer is used without asking the upstream; an
    answer that reads correctly is stored; and when the upstream fails, an older
    cached answer is returned instead of nothing, with the failure still in
    `status` and `status.cached_at` saying when that answer was fetched. The cache
    also remembers how each request went, so a failure says if it is not the first.

    `skip` says why the upstream is not to be asked now (see `resting`). The cache still answers.
    """
    started = time.perf_counter()

    def done(outcome: _Outcome, cached_at: datetime | None = None) -> AdapterResult:
        found = outcome.records or []
        records = _filter_records(found, query)
        details = [outcome.detail] if outcome.detail else []
        if len(records) < len(found):
            # Not marked is not the same as not proven: Hexagon's search results leave the mark out.
            details.append(f"{len(found) - len(records)} more not marked as formally proven")
        if unreadable := outcome.unreadable:
            details.append(f"{len(unreadable)} more left out, not in the expected format ({unreadable[0]})")
        if outcome.remark:
            details.append(outcome.remark)
        status = UpstreamStatus(
            upstream=adapter.name,
            state=outcome.state,
            results=len(records),
            latency_ms=round((time.perf_counter() - started) * 1000),
            detail="; ".join(details) or None,
            quota_remaining=outcome.quota,
            cached_at=cached_at,
        )
        return AdapterResult(records, status)

    def asked(outcome: _Outcome, cached_at: datetime | None = None) -> AdapterResult:
        """`done`, after a request was sent."""
        result = done(outcome, cached_at)
        if cache is not None:
            cache.put_call(result.status)
            if outcome.state != UpstreamState.ok and (failing := _failing(cache.get_calls(adapter.name))):
                result.status.detail = "; ".join(filter(None, (result.status.detail, failing)))
        return result

    if adapter.local_search is not None:
        try:
            response = adapter.local_search(query)
        except Exception as exc:  # the data file is missing, damaged or in another format
            detail = f"cannot read its local data ({_problem(exc)})"
            return done(_Outcome(state=UpstreamState.error, detail=detail))
        return done(_read(adapter, response, query))

    assert adapter.build_request is not None
    request = adapter.build_request(query)
    if adapter.url_env and (own := os.environ.get(adapter.url_env)):
        request = at_address(request, own)  # also what the cache keeps it under, apart from the public one
        adapter = replace(adapter, rate_limit=RateLimit())
    cached = cache.get_response(adapter.name, request, adapter.cache_ttl_s) if cache is not None else None
    if cached is not None and cached.fresh:
        outcome = _read(adapter, cached.response, query)
        if outcome.records is not None:
            outcome.quota = None  # as it was then, not now
            return done(outcome, cached_at=cached.response.fetched_at)
        # The adapter cannot read its own cached answer any more: ask the upstream.

    def without_an_answer(
        outcome: _Outcome, finish: Callable[[_Outcome, datetime | None], AdapterResult]
    ) -> AdapterResult:
        """What stopped it, with an older cached answer instead of nothing when there is one."""
        if cached is not None:
            fallback = _read(adapter, cached.response, query)
            if fallback.records is not None:
                outcome.records, outcome.unreadable = fallback.records, fallback.unreadable
                outcome.remark = fallback.remark
                return finish(outcome, cached.response.fetched_at)
        return finish(outcome, None)

    if skip is not None:
        return without_an_answer(_Outcome(state=UpstreamState.skipped, detail=skip), done)
    try:
        response = await transport.send(adapter, request)
    except httpx.TimeoutException:
        outcome = _Outcome(state=UpstreamState.timeout, detail=f"no answer within {adapter.timeout_s:g} s")
    except MissingCredential as exc:  # nothing was sent
        return without_an_answer(_Outcome(state=UpstreamState.error, detail=str(exc)), done)
    except httpx.HTTPError as exc:
        outcome = _Outcome(state=UpstreamState.error, detail=f"{type(exc).__name__}: {exc}")
    else:
        outcome = _read(adapter, response, query)
        if outcome.records is not None:
            if cache is not None:
                cache.put_response(adapter.name, request, response)
            return asked(outcome)
    return without_an_answer(outcome, asked)
