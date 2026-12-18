import pytest

from mathcite.adapters.base import Query
from mathcite.adapters.theoremgraph.adapter import ADAPTER
from mathcite.schema import Kind, SourceType, UpstreamState
from mathcite.testing import live, replay


def test_happy_maps_mathlib_declarations():
    result = replay(ADAPTER, "happy")

    assert result.status.state == UpstreamState.ok
    assert [r.upstream_id for r in result.records] == [
        "ContractingWith.fixedPoint",
        "ContractingWith.exists_fixedPoint",
        "ContractingWith.fixedPoint_unique",
    ]
    assert [r.kind for r in result.records] == [Kind.definition, Kind.theorem, Kind.theorem]
    first = result.records[0]
    assert first.source.type == SourceType.lean
    assert first.source.id == "mathlib4/ContractingWith.fixedPoint"  # as LeanSearch's, so the two merge
    assert first.source.title is None  # the module is not in the response, so it is left empty
    assert first.source.url == (
        "https://leanprover-community.github.io/mathlib4_docs/find/?pattern=ContractingWith.fixedPoint#doc"
    )
    assert first.statement_latex.startswith("ContractingWith.fixedPoint.{u_1} {α : Type u_1} [MetricSpace α]")
    assert first.statement_text is not None
    assert first.statement_text.startswith("The unique fixed point of a contracting map")
    assert first.license.spdx == "Apache-2.0"


def test_a_refused_query_is_data_not_an_exception():
    result = replay(ADAPTER, "no-query")

    assert result.status.state == UpstreamState.error
    assert result.status.detail is not None and result.status.detail.startswith("HTTP 422")
    assert result.records == []


@pytest.mark.live
def test_live_response_still_maps():
    result = live(ADAPTER, Query(text="every contraction on a complete metric space has a unique fixed point", limit=2))

    assert result.status.state == UpstreamState.ok, result.status.detail
    assert result.status.detail is None  # not one result left out for its format
    assert result.records
