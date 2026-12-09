"""The adapter contract, and the one generic function that runs any adapter.

An adapter is a declaration plus two pure functions:

    build_request(query)          -> HttpRequest           (no IO)
    to_records(body, fetched_at)  -> list[SourceRecord]    (no IO)

Everything else (pacing, credentials, timeouts, turning failures into an
UpstreamStatus) is done once, here and in http.py, for every upstream.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from ..http import HttpRequest, HttpResponse, MissingCredential, Transport
from ..schema import SourceRecord, SourceType, UpstreamState, UpstreamStatus


class Query(BaseModel):
    """What the pipeline asks every upstream. Adapters ignore the parts they cannot use."""

    text: str
    limit: int = Field(5, ge=1, le=20)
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


def _rate_limited_by_status(response: HttpResponse) -> bool:
    return response.status == 429


@dataclass(frozen=True)
class Adapter:
    name: str
    summary: str  # one line, for lists
    description: str  # what it does, what it does not, what to use instead
    docs_url: str
    covers: tuple[SourceType, ...]
    terms: str  # license of the content and terms of the service, as far as known
    build_request: Callable[[Query], HttpRequest] | None  # None for a local source
    to_records: Callable[[Any, datetime], list[SourceRecord]]
    home: Path  # the adapter's directory
    timeout_s: float = 20.0
    rate_limit: RateLimit = RateLimit()
    auth: Auth | None = None
    is_rate_limited: Callable[[HttpResponse], bool] = _rate_limited_by_status
    read_quota: Callable[[Any], int | None] | None = None
    notes: tuple[str, ...] = ()  # operational caveats, one fact each
    fixtures_subdir: str = ""
    # A local source answers from data shipped in the package instead of over HTTP.
    # It returns the same HttpResponse shape, with fetched_at = when the data was read
    # from its origin, so the rest of run_adapter treats both kinds alike.
    local_search: Callable[[Query], HttpResponse] | None = None

    @property
    def is_local(self) -> bool:
        return self.local_search is not None

    @property
    def fixtures_dir(self) -> Path:
        return self.home / "fixtures" / self.fixtures_subdir


@dataclass
class AdapterResult:
    records: list[SourceRecord] = field(default_factory=list)
    status: UpstreamStatus | None = None


def _brief(body: Any) -> str:
    if isinstance(body, dict):
        for key in ("error_message", "detail", "message", "error"):
            if body.get(key):
                return str(body[key])[:200]
    return str(body)[:200]


async def run_adapter(adapter: Adapter, query: Query, transport: Transport) -> AdapterResult:
    """Run one upstream. Its failures come back as data in `status`, never as exceptions."""
    started = time.perf_counter()

    def done(state: UpstreamState, records: list[SourceRecord] | None = None, **kw: Any) -> AdapterResult:
        records = records or []
        status = UpstreamStatus(
            upstream=adapter.name,
            state=state,
            results=len(records),
            latency_ms=round((time.perf_counter() - started) * 1000),
            **kw,
        )
        return AdapterResult(records, status)

    try:
        if adapter.local_search is not None:
            response = adapter.local_search(query)
        else:
            response = await transport.send(adapter, adapter.build_request(query))
    except httpx.TimeoutException:
        return done(UpstreamState.timeout, detail=f"no answer within {adapter.timeout_s:g} s")
    except MissingCredential as exc:
        return done(UpstreamState.error, detail=str(exc))
    except httpx.HTTPError as exc:
        return done(UpstreamState.error, detail=f"{type(exc).__name__}: {exc}")
    except OSError as exc:  # a local source whose data file is missing or unreadable
        return done(UpstreamState.error, detail=f"{type(exc).__name__}: {exc}")

    quota = None
    if adapter.read_quota is not None:
        try:
            quota = adapter.read_quota(response.body)
        except Exception:  # a quota field is a nicety, never a reason to fail
            quota = None

    if adapter.is_rate_limited(response):
        return done(UpstreamState.rate_limited, detail=_brief(response.body), quota_remaining=quota)
    if not 200 <= response.status < 300:
        return done(
            UpstreamState.error,
            detail=f"HTTP {response.status}: {_brief(response.body)}",
            quota_remaining=quota,
        )
    try:
        records = adapter.to_records(response.body, response.fetched_at)
    except Exception as exc:  # the upstream changed its response shape
        return done(
            UpstreamState.error,
            detail=f"unexpected response shape ({type(exc).__name__}: {exc})",
            quota_remaining=quota,
        )
    return done(UpstreamState.ok, records, quota_remaining=quota)
