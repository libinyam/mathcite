"""Helpers for adapter tests: replay a fixture with no network, or call the upstream live."""

from __future__ import annotations

import asyncio
from pathlib import Path

from .adapters.base import Adapter, AdapterResult, Query, run_adapter
from .http import Fixture, LiveTransport, ReplayTransport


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
