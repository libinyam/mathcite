import asyncio
from datetime import UTC, datetime

from mathcite.adapters import LEANSEARCH, MATHOVERFLOW, THEOREMSEARCH, Query
from mathcite.cache import Cache
from mathcite.http import LiveTransport, ReplayTransport
from mathcite.pipeline import search
from mathcite.pipeline.merge import build_cards
from mathcite.render import render_search
from mathcite.schema import Kind, License, Source, SourceRecord, UpstreamState
from mathcite.testing import load_fixture

QUERY = Query(text="complete metric space contraction has a unique fixed point", limit=3)


def _search(fixtures):
    return asyncio.run(search([THEOREMSEARCH, LEANSEARCH], QUERY, ReplayTransport(fixtures)))


def test_search_returns_cards_from_both_upstreams():
    result = _search(
        {
            "theoremsearch": load_fixture(THEOREMSEARCH, "happy"),
            "leansearch": load_fixture(LEANSEARCH, "happy"),
        }
    )

    ids = [card.card_id for card in result.cards]
    assert ids[0] == "arxiv:1703.00771v2#thm-1.1"
    assert "lean:mathlib4/ContractingWith.fixedPoint_unique" in ids
    assert [s.state for s in result.upstreams] == [UpstreamState.ok, UpstreamState.ok]
    for card in result.cards:
        assert card.verification.source == "unverified"  # nothing is checked yet
        assert {p.field for p in card.provenance} >= {"statement_latex", "source"}


def test_one_upstream_failing_does_not_sink_the_others():
    result = _search(
        {
            "theoremsearch": load_fixture(THEOREMSEARCH, "happy"),
            "leansearch": load_fixture(LEANSEARCH, "synthetic-timeout"),
        }
    )

    assert len(result.cards) == 3
    assert result.upstreams[1].state == UpstreamState.timeout
    assert "leansearch timeout" in render_search(result)


def test_formal_only_leaves_papers_and_mathlib_alone():
    fixtures = {a.name: load_fixture(a, "happy") for a in (THEOREMSEARCH, LEANSEARCH)}
    query = QUERY.model_copy(update={"formal_only": True})
    result = asyncio.run(search([THEOREMSEARCH, LEANSEARCH], query, ReplayTransport(fixtures)))

    assert [s.results for s in result.upstreams] == [3, 3]


def test_forum_card_carries_answers_with_their_attribution():
    fixture = load_fixture(MATHOVERFLOW, "happy")
    result = asyncio.run(
        search([MATHOVERFLOW], Query(**fixture.query), ReplayTransport({"mathoverflow": fixture}))
    )

    card = next(c for c in result.cards if c.card_id == "forum:mathoverflow/89670")
    [answer] = card.answers
    assert answer.authors == ["Bill Johnson"]
    assert "answers" in {p.field for p in card.provenance}
    rendered = render_search(result)
    assert "- answer (accepted, score 4) by Bill Johnson, CC-BY-SA-3.0: " in rendered
    assert answer.url is not None and answer.url in rendered


def _record(version: str, upstream: str = "theoremsearch") -> SourceRecord:
    return SourceRecord(
        upstream=upstream,
        kind=Kind.theorem,
        statement_latex="Let $X$ be compact. Then $X$ is complete.",
        source=Source(type="arxiv", id="2401.01234", version=version, label="Theorem 2.1"),
        license=License(),
        fetched_at=datetime(2026, 12, 9, tzinfo=UTC),
    )


def test_two_versions_of_one_theorem_merge_into_one_card():
    cards = build_cards([_record("v2"), _record("v1"), _record("v2", upstream="other")])

    assert len(cards) == 1
    assert cards[0].card_id == "arxiv:2401.01234v2#thm-2.1"
    assert [a.card_id for a in cards[0].also_in] == ["arxiv:2401.01234v1#thm-2.1"]
    assert cards[0].also_in[0].relation == "same"


def test_search_with_a_cache_stores_cards_for_library_callers(tmp_path):
    cache = Cache(tmp_path / "cache.sqlite3")
    fixture = load_fixture(THEOREMSEARCH, "happy")
    result = asyncio.run(search([THEOREMSEARCH], QUERY, ReplayTransport({"theoremsearch": fixture}), cache))

    assert cache.get_card(result.cards[0].card_id) == result.cards[0]


def test_live_transport_locks_work_across_event_loops():
    transport = LiveTransport()

    async def acquire() -> asyncio.Lock:
        lock = transport._lock("theoremsearch")
        async with lock:
            return lock

    first = asyncio.run(acquire())
    second = asyncio.run(acquire())
    assert first is not second
