import asyncio
import dataclasses
import json
from datetime import UTC, datetime

from mathcite.adapters import (
    AI_RESULTS,
    HEXAGON,
    LEANSEARCH,
    MATHOVERFLOW,
    THEOREMGRAPH,
    THEOREMSEARCH,
    Query,
)
from mathcite.cache import Cache
from mathcite.http import LiveTransport, ReplayTransport
from mathcite.pipeline import find_formal, search
from mathcite.pipeline.merge import build_cards
from mathcite.render import render_search
from mathcite.schema import Kind, License, Source, SourceRecord, UpstreamState
from mathcite.testing import load_fixture, replay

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


def test_a_broken_local_source_does_not_sink_the_others():
    broken = dataclasses.replace(AI_RESULTS, local_search=lambda query: json.loads("{bad"))
    fixture = load_fixture(HEXAGON, "happy")
    transport = ReplayTransport({HEXAGON.name: fixture})

    result = asyncio.run(search([broken, HEXAGON], Query(**fixture.query), transport))

    assert [s.state for s in result.upstreams] == [UpstreamState.error, UpstreamState.ok]
    assert result.cards and all(p.upstream == HEXAGON.name for c in result.cards for p in c.provenance)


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


def _lean(upstream: str, name: str, type_: str = "True") -> SourceRecord:
    return SourceRecord(
        upstream=upstream,
        upstream_id=name,
        kind=Kind.theorem,
        statement_latex=type_,
        source=Source(type="lean", id=f"mathlib4/{name}"),
        license=License(),
        fetched_at=datetime(2026, 12, 18, tzinfo=UTC),
    )


def test_a_type_leansearch_cut_is_taken_whole_from_the_other_upstream():
    [cut] = replay(LEANSEARCH, "cut-type").records
    name = cut.source.id.removeprefix("mathlib4/")
    whole = _lean("theoremgraph", name, f"{name} {{E : Type}} : True")

    [card] = build_cards([cut, whole])
    stated = next(p for p in card.provenance if p.field == "statement_latex")
    assert card.statement_latex == whole.statement_latex and stated.upstream == "theoremgraph"
    assert card.source == cut.source  # with the module, which the other does not give
    assert all(p.upstream == "leansearch" for p in card.provenance if p.field != "statement_latex")
    # Each field has the time of the answer it is from, and the two were not fetched together.
    assert cut.fetched_at != whole.fetched_at
    assert stated.fetched_at == whole.fetched_at
    assert all(p.fetched_at == cut.fetched_at for p in card.provenance if p.field != "statement_latex")

    # A blank type is not a whole one: the cut one stays, unless a third upstream has it whole.
    blank = _lean("other", name, " \n")
    [card] = build_cards([cut, blank])
    stated = next(p for p in card.provenance if p.field == "statement_latex")
    assert card.statement_latex == cut.statement_latex
    assert (stated.upstream, stated.fetched_at) == ("leansearch", cut.fetched_at)
    [card] = build_cards([cut, blank, whole])
    assert card.statement_latex == whole.statement_latex

    # Nothing is replaced when LeanSearch gave the type whole.
    [card] = build_cards([_lean("leansearch", name, "∀ {E : Type}, True"), whole])
    assert card.statement_latex == "∀ {E : Type}, True"


def _find_formal(leansearch: str = "happy"):
    fixtures = {
        LEANSEARCH.name: load_fixture(LEANSEARCH, leansearch),
        THEOREMGRAPH.name: load_fixture(THEOREMGRAPH, "happy"),
    }
    return asyncio.run(find_formal(QUERY.text, ReplayTransport(fixtures), limit=QUERY.limit))


def test_find_formal_combines_both_rankings_and_names_each_rank():
    candidates, result = _find_formal()

    assert [(c.name.removeprefix("ContractingWith."), c.match_evidence) for c in candidates] == [
        ("fixedPoint_unique", "leansearch rank 1, theoremgraph rank 3; not judged"),
        ("fixedPoint", "leansearch rank 3, theoremgraph rank 1; not judged"),
        ("efixedPoint'", "leansearch rank 2; not judged"),
    ]
    assert all(c.match == "candidate" for c in candidates)
    # What both found comes first: 1/61 + 1/63 twice, then 1/62 twice; of equals, the first listed.
    # The fourth is past the limit but still has a card.
    assert [card.source.id.removeprefix("mathlib4/ContractingWith.") for card in result.cards] == [
        "fixedPoint_unique", "fixedPoint", "efixedPoint'", "exists_fixedPoint",
    ]


def test_other_searches_keep_the_upstreams_apart_and_in_order():
    cards = build_cards([_lean("one", n) for n in "ABC"] + [_lean("two", n) for n in "DCB"])

    assert [c.source.id for c in cards] == [f"mathlib4/{n}" for n in "ABCD"]


def test_find_formal_answers_when_one_upstream_is_down():
    candidates, result = _find_formal(leansearch="synthetic-timeout")

    assert [c.match_evidence for c in candidates] == [f"theoremgraph rank {r}; not judged" for r in (1, 2, 3)]
    assert [s.state for s in result.upstreams] == [UpstreamState.timeout, UpstreamState.ok]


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
