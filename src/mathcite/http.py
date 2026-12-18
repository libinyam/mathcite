"""One request/response shape and three transports: live, recording and replay.

Adapters only build an HttpRequest and read a parsed body; they never do IO.
The transport is the only place that touches the network, and the only place
that adds credentials, so a recorded fixture can never contain a key.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import urlsplit
from weakref import WeakKeyDictionary

import httpx

from . import __version__

if TYPE_CHECKING:
    from .adapters.base import Auth, RateLimit

USER_AGENT = f"mathcite/{__version__}"


class Endpoint(Protocol):
    """What a transport needs to know about the service it calls. Every Adapter is one;
    so is a source a check reads (e.g. arXiv's HTML). `name` also keys fixtures."""

    @property
    def name(self) -> str: ...
    @property
    def timeout_s(self) -> float: ...
    @property
    def rate_limit(self) -> RateLimit: ...
    @property
    def auth(self) -> Auth | None: ...


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    params: dict[str, str] | None = None
    json_body: Any = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"method": self.method, "url": self.url}
        if self.params:
            out["params"] = self.params
        if self.json_body is not None:
            out["json"] = self.json_body
        return out


def at_address(request: HttpRequest, address: str) -> HttpRequest:
    """The same request to another copy of the service, at `address` ('http://localhost:8088')."""
    return replace(request, url=address.rstrip("/") + urlsplit(request.url).path)


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: Any  # parsed JSON, or the raw text when the body is not JSON
    fetched_at: datetime


class MissingCredential(Exception):
    pass


class ReplayMismatch(AssertionError):
    """The code now builds a different request than the one recorded.

    This is a failure of our code or of the fixture, never of the upstream, so
    it is not turned into an UpstreamStatus.
    """


class Transport(Protocol):
    async def send(self, adapter: Endpoint, request: HttpRequest) -> HttpResponse: ...


class LiveTransport:
    """Calls the real upstream, one request at a time per upstream, at its declared pace.

    Used with `async with`, reuses one HTTP client across requests; used directly, opens
    a client per request so nothing is left open when the caller finishes.
    """

    def __init__(self) -> None:
        self._locks: WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = (
            WeakKeyDictionary()
        )
        self._next_allowed: dict[str, float] = {}
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> LiveTransport:
        if self._client is None:
            headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9"}
            self._client = httpx.AsyncClient(headers=headers, follow_redirects=True)
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._client is not None:
            client, self._client = self._client, None
            await client.aclose()

    def _lock(self, name: str) -> asyncio.Lock:
        by_name = self._locks.setdefault(asyncio.get_running_loop(), {})
        return by_name.setdefault(name, asyncio.Lock())

    async def send(self, adapter: Endpoint, request: HttpRequest) -> HttpResponse:
        async with self._lock(adapter.name):
            wait = self._next_allowed.get(adapter.name, 0.0) - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            pause = adapter.rate_limit.min_interval_s
            try:
                response = await self._send(adapter, request)
                pause = max(pause, adapter.rate_limit.backoff_s(response.body))
                return response
            finally:
                self._next_allowed[adapter.name] = time.monotonic() + pause

    async def _send(self, adapter: Endpoint, request: HttpRequest) -> HttpResponse:
        params = dict(request.params or {})
        if adapter.auth is not None:
            key = os.environ.get(adapter.auth.env)
            if key:
                params[adapter.auth.param] = key
            elif adapter.auth.required:
                raise MissingCredential(f"set {adapter.auth.env} to use {adapter.name}")
        if self._client is not None:
            r = await self._client.request(
                request.method,
                request.url,
                params=params or None,
                json=request.json_body,
                timeout=adapter.timeout_s,
            )
        else:
            headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9"}
            async with httpx.AsyncClient(
                timeout=adapter.timeout_s, headers=headers, follow_redirects=True
            ) as client:
                r = await client.request(
                    request.method, request.url, params=params or None, json=request.json_body
                )
        try:
            body = r.json()
        except ValueError:
            body = r.text
        return HttpResponse(r.status_code, body, datetime.now(UTC))


@dataclass
class RecordingTransport:
    """Live transport that also keeps every exchange, for writing fixtures."""

    inner: LiveTransport = field(default_factory=LiveTransport)
    calls: list[tuple[HttpRequest, HttpResponse]] = field(default_factory=list)

    async def __aenter__(self) -> RecordingTransport:
        await self.inner.__aenter__()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.inner.__aexit__(*exc)

    async def send(self, adapter: Endpoint, request: HttpRequest) -> HttpResponse:
        response = await self.inner.send(adapter, request)
        self.calls.append((request, response))
        return response


@dataclass
class Fixture:
    """A recorded (or, with a 'synthetic-' name, hand-written) exchange with one upstream."""

    name: str
    description: str
    recorded_at: datetime
    synthetic: bool
    query: dict[str, Any]
    calls: list[dict[str, Any]]

    @classmethod
    def load(cls, path: Path) -> Fixture:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["recorded_at"] = datetime.fromisoformat(data["recorded_at"])
        return cls(**data)

    def save(self, path: Path) -> None:
        data = {
            "name": self.name,
            "description": self.description,
            "recorded_at": self.recorded_at.isoformat(),
            "synthetic": self.synthetic,
            "query": self.query,
            "calls": self.calls,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class ReplayTransport:
    """Answers from fixtures, with no network. Each fixture is used in call order.

    A recorded response of {"timeout": true} replays as a timeout.
    """

    def __init__(self, fixtures: dict[str, Fixture]) -> None:
        self._fixtures = fixtures
        self._queues = {name: list(fx.calls) for name, fx in fixtures.items()}

    async def send(self, adapter: Endpoint, request: HttpRequest) -> HttpResponse:
        queue = self._queues.get(adapter.name)
        if not queue:
            raise ReplayMismatch(f"no recorded call left for {adapter.name}")
        call = queue.pop(0)
        if call["req"] != request.to_dict():
            raise ReplayMismatch(
                f"{adapter.name}: request differs from the fixture\n"
                f"  recorded: {call['req']}\n  built:    {request.to_dict()}"
            )
        res = call["res"]
        if res.get("timeout"):
            raise httpx.ReadTimeout("replayed timeout")
        return HttpResponse(res["status"], res.get("body"), self._fixtures[adapter.name].recorded_at)
