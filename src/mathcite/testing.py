"""Helpers for adapter tests: replay a fixture with no network, or call the upstream live."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import httpx

from .adapters.base import Adapter, AdapterResult, Query, run_adapter
from .http import Endpoint, Fixture, HttpRequest, HttpResponse, LiveTransport, ReplayTransport


def fixture_path(adapter: Adapter, scenario: str) -> Path:
    return adapter.fixtures_dir / f"{scenario}.json"


def load_fixture(adapter: Adapter, scenario: str) -> Fixture:
    return Fixture.load(fixture_path(adapter, scenario))


def replay(adapter: Adapter, scenario: str) -> AdapterResult:
    """Run the adapter on the query stored in the fixture, answering from the fixture."""
    fixture = load_fixture(adapter, scenario)
    query = Query(**fixture.query)
    return asyncio.run(run_adapter(adapter, query, ReplayTransport({adapter.name: fixture})))


def live(adapter: Adapter, query: Query) -> AdapterResult:
    return asyncio.run(run_adapter(adapter, query, LiveTransport()))


@contextmanager
def watching_outages() -> Generator[list[str]]:
    """Note every live call that found its upstream down: no answer in time, no
    connection, or a 5xx. A live test that fails after one of these says the upstream
    was down that day, not that its responses changed shape (and a 429 is not here:
    a new limit is drift)."""
    seen: list[str] = []
    send = LiveTransport._send

    async def watched(self: LiveTransport, adapter: Endpoint, request: HttpRequest) -> HttpResponse:
        try:
            response = await send(self, adapter, request)
        except httpx.TimeoutException:
            seen.append(f"{adapter.name}: no answer within {adapter.timeout_s:g} s")
            raise
        except httpx.TransportError as exc:
            seen.append(f"{adapter.name}: {type(exc).__name__}")
            raise
        if response.status >= 500:
            seen.append(f"{adapter.name}: HTTP {response.status}")
        return response

    LiveTransport._send = watched
    try:
        yield seen
    finally:
        LiveTransport._send = send
