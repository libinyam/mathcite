"""A search does not wait for an upstream that kept failing slowly just now, if others can answer."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from mathcite.adapters import LEANSEARCH, THEOREMSEARCH, Query
from mathcite.adapters.base import REST_FOR
from mathcite.cache import Cache
from mathcite.http import HttpResponse
from mathcite.pipeline import search
from mathcite.render import render_upstreams
from mathcite.schema import UpstreamState, UpstreamStatus
from mathcite.testing import load_fixture

T0 = datetime(2026, 12, 18, 12, tzinfo=UTC)
QUERY = Query(text="complete metric space contraction has a unique fixed point", limit=3)
BODIES = {a.name: load_fixture(a, "happy").calls[0]["res"]["body"] for a in (THEOREMSEARCH, LEANSEARCH)}
TIMEOUT, ERROR, OK = UpstreamState.timeout, UpstreamState.error, UpstreamState.ok


class Clock:
    now = T0

    def __call__(self) -> datetime:
        return self.now


class Upstreams:
    """Every upstream answers; `asked` lists who was asked."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.asked: list[str] = []

    async def send(self, adapter, request):
        self.asked.append(adapter.name)
        return HttpResponse(200, BODIES[adapter.name], self.clock.now)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def cache(tmp_path, clock):
    return Cache(tmp_path / "cache.sqlite3", now=clock)


def went(cache, adapter, *calls):
    """Earlier calls, oldest first: (state, seconds)."""
    for state, seconds in calls:
        cache.put_call(UpstreamStatus(upstream=adapter.name, state=state, latency_ms=round(seconds * 1000)))


def run(cache, clock, adapters=(THEOREMSEARCH, LEANSEARCH)):
    upstreams = Upstreams(clock)
    result = asyncio.run(search(adapters, QUERY, upstreams, cache))
    return upstreams.asked, {s.upstream: s for s in result.upstreams}, result


def test_one_that_keeps_failing_slowly_is_skipped_and_the_search_says_so(cache, clock):
    went(cache, LEANSEARCH, (TIMEOUT, 20), (ERROR, 15.2))
    asked, statuses, result = run(cache, clock)

    assert asked == ["theoremsearch"] and result.cards
    assert statuses["leansearch"].state == UpstreamState.skipped
    assert render_upstreams(result.upstreams).endswith(
        "leansearch skipped (not asked: its last 2 calls failed after 20 s and 15 s; it is asked again after "
        "12:10 UTC, or now by a search that asks only it)"
    )
    assert len(cache.get_calls("leansearch")) == 2  # skipping it is not a call


def test_it_is_asked_again_after_a_while(cache, clock):
    went(cache, LEANSEARCH, (TIMEOUT, 20), (TIMEOUT, 20))
    clock.now = T0 + REST_FOR
    asked, statuses, _ = run(cache, clock)

    assert "leansearch" in asked and statuses["leansearch"].state == OK


@pytest.mark.parametrize(
    "calls",
    [
        [(TIMEOUT, 20)],
        [(TIMEOUT, 20), (OK, 3)],
        [(TIMEOUT, 20), (OK, 3), (TIMEOUT, 20)],
        [(ERROR, 0.4), (ERROR, 0.4)],  # as when a pattern cannot be read: about the query, and no wait
        [(TIMEOUT, 20), (ERROR, 0.4)],
    ],
)
def test_anything_less_is_asked_as_usual(cache, clock, calls):
    went(cache, LEANSEARCH, *calls)

    assert run(cache, clock)[0] == ["theoremsearch", "leansearch"]


def test_it_is_asked_when_nobody_else_would_answer(cache, clock):
    went(cache, LEANSEARCH, (TIMEOUT, 20), (TIMEOUT, 20))
    assert run(cache, clock, [LEANSEARCH])[0] == ["leansearch"]

    went(cache, LEANSEARCH, (TIMEOUT, 20), (TIMEOUT, 20))
    went(cache, THEOREMSEARCH, (TIMEOUT, 30), (TIMEOUT, 30))
    other = Query(text="not in the cache", limit=3)
    upstreams = Upstreams(clock)
    asyncio.run(search([THEOREMSEARCH, LEANSEARCH], other, upstreams, cache))
    assert upstreams.asked == ["theoremsearch", "leansearch"]


def test_a_skipped_upstream_still_answers_from_the_cache(cache, clock):
    run(cache, clock)
    went(cache, LEANSEARCH, (TIMEOUT, 20), (TIMEOUT, 20))
    asked, statuses, _ = run(cache, clock)
    assert asked == [] and statuses["leansearch"].state == OK  # still fresh: no different from before

    clock.now = T0 + timedelta(seconds=LEANSEARCH.cache_ttl_s, minutes=1)
    went(cache, LEANSEARCH, (TIMEOUT, 20), (TIMEOUT, 20))
    asked, statuses, _ = run(cache, clock)
    assert asked == ["theoremsearch"]
    assert statuses["leansearch"].state == UpstreamState.skipped
    assert (statuses["leansearch"].results, statuses["leansearch"].cached_at) == (3, T0)


def test_without_a_cache_nobody_is_skipped(clock):
    assert run(None, clock)[0] == ["theoremsearch", "leansearch"]
