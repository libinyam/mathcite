import pytest

from mathcite.adapters.base import Query
from mathcite.adapters.leansearch.adapter import ADAPTER, cut_off
from mathcite.schema import Kind, SourceType, UpstreamState
from mathcite.testing import live, replay


def test_happy_maps_mathlib_declarations():
    result = replay(ADAPTER, "happy")

    assert result.status.state == UpstreamState.ok
    first = result.records[0]
    assert first.upstream_id == "ContractingWith.fixedPoint_unique"
    assert first.kind == Kind.theorem
    assert first.source.type == SourceType.lean
    assert first.source.id == "mathlib4/ContractingWith.fixedPoint_unique"
    assert first.source.title == "Mathlib.Topology.MetricSpace.Contracting"
    assert first.source.url is not None
    assert first.source.url.endswith(
        "Mathlib/Topology/MetricSpace/Contracting.html#ContractingWith.fixedPoint_unique"
    )
    assert first.statement_latex.startswith("∀ {α : Type u_1} [inst : MetricSpace α]")
    assert first.license.spdx == "Apache-2.0"
    # LeanSearch reranks: its order is not the order of `distance` (0.208, 0.229, 0.191
    # in this fixture). The upstream order is kept and no score is derived from distance.
    assert [r.upstream_id for r in result.records] == [
        "ContractingWith.fixedPoint_unique",
        "ContractingWith.efixedPoint'",
        "ContractingWith.fixedPoint",
    ]
    assert all(r.score is None for r in result.records)


def test_a_cut_type_is_told_from_a_whole_one():
    [cut] = replay(ADAPTER, "cut-type").records

    assert cut_off(cut.statement_latex)
    assert cut_off(cut.statement_latex[:297] + "...\n")  # also if LeanSearch's limit were lower
    assert not any(cut_off(r.statement_latex) for r in replay(ADAPTER, "happy").records)
    assert not cut_off("∀ (a : ℕ), a ∈ a...*")  # Lean's range without an upper bound


def test_timeout_is_data_not_an_exception():
    result = replay(ADAPTER, "synthetic-timeout")

    assert result.status.state == UpstreamState.timeout
    assert result.records == []


@pytest.mark.live
def test_live_response_still_maps():
    result = live(ADAPTER, Query(text="every contraction on a complete metric space has a unique fixed point", limit=2))

    assert result.status.state == UpstreamState.ok, result.status.detail
    assert result.status.detail is None  # not one result left out for its format
    assert result.records
