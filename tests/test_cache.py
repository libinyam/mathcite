import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from mathcite.adapters import AI_RESULTS, MATHOVERFLOW, THEOREMSEARCH, Query, run_adapter
from mathcite.cache import CALL_MAX_AGE, CARD_MAX_AGE, RESPONSE_MAX_AGE, Cache, default_path
from mathcite.http import HttpResponse, MissingCredential
from mathcite.pipeline.merge import build_cards
from mathcite.render import render_upstreams
from mathcite.schema import UpstreamState
from mathcite.testing import load_fixture

T0 = datetime(2026, 12, 9, 12, tzinfo=UTC)
FIXTURE = load_fixture(THEOREMSEARCH, "happy")
QUERY = Query(**FIXTURE.query)
BODY = FIXTURE.calls[0]["res"]["body"]
TTL = timedelta(seconds=THEOREMSEARCH.cache_ttl_s)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class Stub:
    """A transport that gives the queued answers (or raises the queued errors) in order."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.calls = 0

    async def send(self, adapter, request):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def ok(at: datetime = T0) -> HttpResponse:
    return HttpResponse(200, BODY, at)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def cache(tmp_path, clock):
    return Cache(tmp_path / "cache.sqlite3", now=clock)


def run(cache, transport, adapter=THEOREMSEARCH, query=QUERY):
    return asyncio.run(run_adapter(adapter, query, transport, cache))


def test_fresh_answer_is_reused_without_asking_again(cache, clock):
    upstream = Stub(ok())
    first = run(cache, upstream)
    clock.now = T0 + TTL - timedelta(minutes=1)
    second = run(cache, upstream)

    assert upstream.calls == 1
    assert first.status.cached_at is None
    assert second.status.state == UpstreamState.ok
    assert second.status.cached_at == T0
    assert [r.source.id for r in second.records] == [r.source.id for r in first.records]
    # Provenance keeps the time the upstream gave the answer, not the time it was reused.
    assert all(r.fetched_at == T0 for r in second.records)
    assert "cached 2026-12-09 12:00 UTC" in render_upstreams([second.status])


def test_expired_answer_is_asked_again(cache, clock):
    later = T0 + TTL + timedelta(minutes=1)
    upstream = Stub(ok(), ok(later))
    run(cache, upstream)
    clock.now = later
    second = run(cache, upstream)

    assert upstream.calls == 2
    assert second.status.cached_at is None


@pytest.mark.parametrize(
    ("failure", "state"),
    [
        (httpx.ReadTimeout("slow"), UpstreamState.timeout),
        (httpx.ConnectError("down"), UpstreamState.error),
        (HttpResponse(429, {"detail": "slow down"}, T0), UpstreamState.rate_limited),
        (HttpResponse(503, "unavailable", T0), UpstreamState.error),
        (HttpResponse(200, {"unexpected": "shape"}, T0), UpstreamState.error),
    ],
    ids=["timeout", "connect-error", "rate-limited", "http-503", "changed-shape"],
)
def test_failing_upstream_falls_back_to_an_older_answer(cache, clock, failure, state):
    run(cache, Stub(ok()))
    clock.now = T0 + TTL + timedelta(days=1)
    result = run(cache, Stub(failure))

    assert result.status.state == state  # the failure is still reported
    assert result.status.detail
    assert result.records and result.status.results == len(result.records)
    assert result.status.cached_at == T0
    assert f"showing {len(result.records)} cached results from 2026-12-09 12:00 UTC" in render_upstreams(
        [result.status]
    )


def test_no_fallback_past_the_maximum_age(cache, clock):
    run(cache, Stub(ok()))
    clock.now = T0 + RESPONSE_MAX_AGE + timedelta(days=1)
    result = run(cache, Stub(httpx.ReadTimeout("slow")))

    assert result.status.state == UpstreamState.timeout
    assert result.records == []
    assert result.status.cached_at is None


def test_failures_are_never_stored(cache):
    for failure in (
        HttpResponse(429, {"detail": "slow down"}, T0),
        HttpResponse(500, "oops", T0),
        HttpResponse(200, {"unexpected": "shape"}, T0),
    ):
        assert run(cache, Stub(failure)).records == []

    upstream = Stub(ok())
    assert run(cache, upstream).status.cached_at is None
    assert upstream.calls == 1


def test_without_a_cache_nothing_changes():
    upstream = Stub(ok(), ok())
    run(None, upstream)
    second = run(None, upstream)

    assert upstream.calls == 2
    assert second.status.cached_at is None


def test_cards_outlive_the_session(cache, clock, tmp_path):
    cards = build_cards(run(cache, Stub(ok())).records)
    cache.put_cards(cards)

    reopened = Cache(tmp_path / "cache.sqlite3", now=clock)
    assert reopened.get_card(cards[0].card_id) == cards[0]
    assert reopened.get_card("arxiv:0000.00000v1") is None
    clock.now = T0 + CARD_MAX_AGE + timedelta(days=1)
    assert reopened.get_card(cards[0].card_id) is None


@pytest.mark.parametrize("make", ["directory", "garbage-file"])
def test_unusable_cache_is_a_miss_not_an_error(tmp_path, clock, make):
    path = tmp_path / "cache.sqlite3"
    if make == "directory":
        path.mkdir()
    else:
        path.write_bytes(b"this is not a database" * 100)
    broken = Cache(path, now=clock)

    result = run(broken, Stub(ok()))
    assert result.status.state == UpstreamState.ok and result.records
    broken.put_cards(build_cards(result.records))
    assert broken.get_card(build_cards(result.records)[0].card_id) is None
    assert broken.stats()["cards"] == 0


def test_a_cache_in_another_format_is_rebuilt(tmp_path, clock):
    path = tmp_path / "cache.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE responses (whatever TEXT)")
        conn.execute("PRAGMA user_version = 99")
    conn.close()
    cache = Cache(path, now=clock)

    run(cache, Stub(ok()))
    upstream = Stub()
    assert run(cache, upstream).status.cached_at == T0
    assert upstream.calls == 0


# --- how calls went --------------------------------------------------------------


def states(cache, adapter=THEOREMSEARCH) -> list[str]:
    return [call.state.value for call in cache.get_calls(adapter.name)]


def test_only_requests_that_were_sent_count_as_calls(cache, clock):
    run(cache, Stub(ok()))
    run(cache, Stub())  # answered from the cache
    run(cache, Stub(), adapter=AI_RESULTS, query=Query(text="zeta zeros"))  # a local file
    assert states(cache) == ["ok"]
    assert states(cache, AI_RESULTS) == []

    unsent = run(cache, Stub(MissingCredential("set THE_KEY to use it")), query=Query(text="not in the cache"))
    assert unsent.status.state == UpstreamState.error
    assert states(cache) == ["ok"]

    clock.now = T0 + TTL + timedelta(minutes=1)
    fell_back = run(cache, Stub(httpx.ReadTimeout("slow")))
    assert fell_back.records  # shown from the cache, but the call itself failed
    assert states(cache) == ["timeout"]  # the first call is more than a day old by now


def test_calls_are_forgotten_after_a_day(cache, clock, tmp_path):
    run(cache, Stub(httpx.ReadTimeout("slow")))
    clock.now = T0 + CALL_MAX_AGE + timedelta(minutes=1)

    assert states(cache) == []
    assert Cache(tmp_path / "cache.sqlite3", now=clock).stats()["calls"] == 0  # and deleted on the next start


def test_a_repeated_failure_says_how_often_the_last_calls_failed(cache):
    down = httpx.ConnectError("down")
    first, second = run(cache, Stub(down)), run(cache, Stub(down))
    assert "calls failed" not in first.status.detail  # nothing to add to the failure itself
    assert second.status.detail.endswith("; 2 of its last 2 calls failed")

    answered = run(cache, Stub(ok()))
    assert answered.status.detail is None
    other = Query(text="something not in the cache")
    for _ in range(3):
        last = run(cache, Stub(down), query=other)
    assert "(ConnectError: down; 4 of its last 5 calls failed)" in render_upstreams([last.status])


def test_without_a_cache_a_failure_is_reported_as_before():
    down = httpx.ConnectError("down")
    run(None, Stub(down))
    assert run(None, Stub(down)).status.detail == "ConnectError: down"


def test_a_cache_from_before_calls_were_kept_still_works(tmp_path, clock):
    path = tmp_path / "cache.sqlite3"
    old = Cache(path, now=clock)
    run(old, Stub(ok()))
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE calls")
    conn.close()

    cache = Cache(path, now=clock)
    assert run(cache, Stub()).status.cached_at == T0  # the cached answers are kept
    assert states(cache) == []


def test_cache_never_holds_a_credential(cache, monkeypatch):
    monkeypatch.setenv("STACKEXCHANGE_KEY", "secret-key-123")
    fixture = load_fixture(MATHOVERFLOW, "happy")
    body = fixture.calls[0]["res"]["body"]
    run(cache, Stub(HttpResponse(200, body, T0)), adapter=MATHOVERFLOW, query=Query(**fixture.query))

    stored = b"".join(p.read_bytes() for p in cache.path.parent.glob("cache.sqlite3*"))
    assert b"mathoverflow" in stored
    assert b"secret-key-123" not in stored


def test_default_path_follows_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("MATHCITE_CACHE", "off")
    assert default_path() is None and Cache.default() is None
    monkeypatch.setenv("MATHCITE_CACHE", str(tmp_path / "here.sqlite3"))
    assert default_path() == tmp_path / "here.sqlite3"
    monkeypatch.delenv("MATHCITE_CACHE")
    path = default_path()
    assert path is not None and path.name == "cache.sqlite3"
