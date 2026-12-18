import pytest

from mathcite.adapters.base import Query
from mathcite.adapters.theoremsearch.adapter import ADAPTER
from mathcite.schema import Kind, SourceType, UpstreamState
from mathcite.testing import live, replay


def test_happy_maps_numbered_paper_theorems():
    result = replay(ADAPTER, "happy")

    assert result.status.state == UpstreamState.ok
    assert result.status.results == len(result.records) == 3
    first = result.records[0]
    assert first.kind == Kind.theorem
    assert first.source.type == SourceType.arxiv
    assert (first.source.id, first.source.version) == ("1703.00771", "v2")
    assert first.source.label == "Theorem 1.1"  # taken from `name`; `label` is null upstream
    assert first.source.authors == ["Nihal Yilmaz Özgür", "Nihal Taş"]
    assert first.statement_latex.startswith("\\cite{Ciesielski-2007}")  # copied as written
    assert first.statement_text == "A contraction on a complete metric space has a unique fixed point."
    assert first.license.spdx is None  # not reported, so not guessed
    assert first.license.attribution is not None
    assert "arXiv:1703.00771v2" in first.license.attribution


def test_proofwiki_page_is_the_identity():
    result = replay(ADAPTER, "proofwiki")

    wiki = [r for r in result.records if r.source.type == SourceType.wiki]
    assert wiki, "fixture should contain a ProofWiki hit"
    page = wiki[0]
    name = "Linear_Transformation_from_Finite-Dimensional_Vector_Space_is_Injective_iff_Surjective"
    assert page.source.id == f"proofwiki/{name}"
    assert page.source.label is None
    assert page.title == name.replace("_", " ")  # the page title is the theorem's common name


def test_rate_limit_is_data_not_an_exception():
    result = replay(ADAPTER, "synthetic-rate-limited")

    assert result.status.state == UpstreamState.rate_limited
    assert result.records == []


@pytest.mark.live
def test_live_response_still_maps():
    result = live(ADAPTER, Query(text="every contraction on a complete metric space has a unique fixed point", limit=2))

    assert result.status.state == UpstreamState.ok, result.status.detail
    assert result.status.detail is None  # not one result left out for its format
    assert result.records
