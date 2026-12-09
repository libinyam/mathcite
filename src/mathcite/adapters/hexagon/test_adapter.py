import pytest

from mathcite.adapters.base import Query
from mathcite.adapters.hexagon.adapter import ADAPTER, build_request, short_query
from mathcite.schema import ClaimStatus, Kind, SourceType, UpstreamState
from mathcite.testing import live, replay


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
    assert first.ai_origin.producer == "Anthropic Claude Opus 5.5"
    assert first.ai_origin.contribution == "result"
    assert first.ai_origin.claim_status == ClaimStatus.paper
    assert first.ai_origin.human_understanding == "some"
    # Nothing here was built by mathcite.
    assert first.ai_origin.mathcite_build == "unverified"

    assert second.license.spdx == "CC-BY-SA-4.0"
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


@pytest.mark.live
def test_live_response_still_maps():
    result = live(ADAPTER, Query(text="Hirsch conjecture", limit=2))

    assert result.status.state == UpstreamState.ok, result.status.detail
