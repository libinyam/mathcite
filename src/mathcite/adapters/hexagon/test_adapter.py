import asyncio
from datetime import UTC, datetime

import pytest

from mathcite.adapters.base import Query, run_adapter
from mathcite.adapters.hexagon.adapter import ADAPTER, build_request, items, short_query, to_record
from mathcite.http import ReplayTransport
from mathcite.schema import ClaimStatus, Kind, SourceType, UpstreamState
from mathcite.testing import live, load_fixture, replay


def test_happy_maps_a_recorded_work():
    result = replay(ADAPTER, "happy")

    assert result.status.state == UpstreamState.ok
    [work] = result.records
    assert work.upstream_id == "hexagon:2611.01335v2"
    assert work.kind == Kind.other
    assert work.source.type == SourceType.preprint
    assert work.source.id == "hexagon/2611.01335"
    assert work.source.version == "v2"
    assert work.source.title == "A counterexample to the Hirsch conjecture in dimension 14"
    assert work.source.url == "https://hexagonmath.org/abs/2611.01335v2"
    assert work.source.authors == ["Valen Venkatesh"]
    assert work.source.year == 2026
    assert work.statement_latex.startswith("We give a bounded counterexample to the Hirsch conjecture")
    assert work.license.spdx == "CC-BY-4.0"
    assert work.ai_origin is not None
    assert work.ai_origin.producer == (
        "Anthropic Claude Fable 5.2; OpenAI Codex GPT-6.2 Astra; Lean 4.36.0 with Mathlib; "
        "Python 3 (exact-arithmetic checkers)"
    )
    assert work.ai_origin.contribution == "result"
    assert work.ai_origin.human_understanding == "some"
    # Its Lean proofs are linked only in free-text `comments`, and the list endpoint has
    # no `formalizations`: the card stays 'paper' rather than guess from prose.
    assert work.ai_origin.claim_status == ClaimStatus.paper
    assert work.ai_origin.formalization_urls == []


def test_shape_maps_works_and_drops_withdrawn():
    result = replay(ADAPTER, "synthetic-shape")

    assert result.status.state == UpstreamState.ok
    assert [r.source.id for r in result.records] == ["hexagon/2612.00001", "hexagon/2612.00002"]
    first, second = result.records
    assert first.kind == Kind.other
    assert first.source.type == SourceType.preprint
    assert first.source.version == "v1"
    assert first.source.year == 2026
    assert first.source.url == "https://hexagonmath.org/abs/2612.00001v1"
    assert first.license.spdx == "CC-BY-4.0"
    assert first.ai_origin is not None
    assert first.ai_origin.producer == "Anthropic Claude Opus 5.5"
    assert first.ai_origin.contribution == "result"
    assert first.ai_origin.claim_status == ClaimStatus.paper
    assert first.ai_origin.human_understanding == "some"

    assert second.license.spdx == "CC-BY-SA-4.0"
    assert second.ai_origin is not None
    assert second.ai_origin.producer == "not declared"
    assert second.ai_origin.claim_status == ClaimStatus.formal
    assert second.ai_origin.formalization_urls == [
        "https://palomar-registry.org/entry?id=PLACEHOLDER&version=1"
    ]


def test_rate_limited_is_data_not_an_exception():
    result = replay(ADAPTER, "synthetic-rate-limited")

    assert result.status.state == UpstreamState.rate_limited
    assert result.records == []


def test_query_is_cut_to_whole_words_within_50_bytes():
    long = "every simple polytope satisfies the Hirsch conjecture bound on diameter"
    cut = short_query(long)
    assert len(cut.encode("utf-8")) <= 50
    assert long.startswith(cut) and not cut.endswith(" ")
    assert build_request(Query(text=long, limit=3)).params == {"q": cut, "limit": "3"}
    # One long word with no space still yields something within the limit.
    assert len(short_query("ä" * 40).encode("utf-8")) <= 50


def test_formal_only_keeps_only_formal_works():
    fixture = load_fixture(ADAPTER, "synthetic-shape")
    query = Query(**fixture.query).model_copy(update={"formal_only": True})
    result = asyncio.run(run_adapter(ADAPTER, query, ReplayTransport({ADAPTER.name: fixture})))

    assert result.status.state == UpstreamState.ok
    assert result.status.results == 1
    assert [r.source.id for r in result.records] == ["hexagon/2612.00002"]


def test_six_digit_and_non_numeric_ids_do_not_sink_the_batch():
    now = datetime(2026, 12, 12, tzinfo=UTC)
    body = {
        "works": [
            {"id": "hexagon:2612.123456v1", "title": "Six digits"},
            {"id": "hexagon:special-entry", "title": "Slug id", "versionNumber": 2},
        ]
    }
    records = [to_record(item, now) for item in items(body)]

    assert [(r.source.id, r.source.version) for r in records if r] == [
        ("hexagon/2612.123456", "v1"),
        ("hexagon/special-entry", "v2"),
    ]


@pytest.mark.live
def test_live_response_still_maps():
    result = live(ADAPTER, Query(text="Hirsch conjecture", limit=2))

    assert result.status.state == UpstreamState.ok, result.status.detail
    assert result.status.detail is None  # not one result left out for its format
