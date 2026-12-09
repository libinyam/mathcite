import asyncio
from datetime import UTC, datetime

from theorem_cards.adapters import LEANSEARCH, THEOREMSEARCH, Query
from theorem_cards.http import ReplayTransport
from theorem_cards.pipeline import search
from theorem_cards.pipeline.merge import build_cards
from theorem_cards.render import render_search
from theorem_cards.schema import Kind, License, Source, SourceRecord, UpstreamState
from theorem_cards.testing import load_fixture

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
