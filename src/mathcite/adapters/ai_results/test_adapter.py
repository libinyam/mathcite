import asyncio
import dataclasses
import json
from pathlib import Path

from mathcite.adapters.ai_results import adapter as ai
from mathcite.adapters.base import Query, run_adapter
from mathcite.ai_results.ingest import CATALOG_FORMAT, CATALOG_PATH, load_manifest
from mathcite.http import ReplayTransport
from mathcite.schema import ClaimStatus, FormalMatch, SourceType, Status, UpstreamState


def run(query: Query):
    return asyncio.run(run_adapter(ai.ADAPTER, query, ReplayTransport({})))


def test_committed_catalog_matches_the_manifest_pins():
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    assert catalog["format"] == CATALOG_FORMAT
    pins = {p.name: p.commit for p in load_manifest()}
    assert {s["name"]: s["commit"] for s in catalog["sources"]} == pins
    assert sum(s["entries"] for s in catalog["sources"]) == len(catalog["entries"])
    for entry in catalog["entries"]:
        assert entry["ai_origin"]["commit"] == pins[entry["source"]["id"].split("/")[0]]


def test_search_finds_a_formal_math_project_with_its_lean_statement():
    result = run(Query(text="Riemann zeta function zeros", limit=5, formal_only=True))

    assert result.status.state == UpstreamState.ok
    hit = next(r for r in result.records if r.source.id == "anthropic-formal-math/zeta23")
    assert hit.source.type == SourceType.preprint
    assert hit.ai_origin.claim_status == ClaimStatus.formal
    assert hit.ai_origin.contribution == "formalization"
    assert hit.ai_origin.paper == "arXiv:2608.13637"
    assert hit.ai_origin.repo == "github.com/anthropics/formal-math"
    # The producer's statement is not mathcite's check.
    assert hit.ai_origin.mathcite_build == Status.unverified
    assert hit.formal, "comparator configuration names the theorem"
    lean = hit.formal[0]
    assert lean.match == FormalMatch.candidate
    assert lean.version == hit.ai_origin.commit
    assert lean.url.startswith(f"https://github.com/anthropics/formal-math/blob/{hit.ai_origin.commit}/")


def test_formal_only_drops_paper_only_results():
    every = run(Query(text="bin packing approximation hardness", limit=20)).records
    formal = run(Query(text="bin packing approximation hardness", limit=20, formal_only=True)).records

    assert any(r.ai_origin.claim_status == ClaimStatus.paper for r in every)
    assert formal and all(r.ai_origin.claim_status == ClaimStatus.formal for r in formal)


def test_only_a_recorded_check_sets_mathcite_build(tmp_path, monkeypatch):
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    entry = next(e for e in catalog["entries"] if e["source"]["id"] == "anthropic-formal-math/zeta23")
    origin = entry["ai_origin"]
    check = {
        "repo": origin["repo"],
        "commit": origin["commit"],
        "path": origin["path"],
        "status": "passed",
        "detail": "lake build: 0 sorry outside challenge files",
        "checked_at": "2026-12-09T00:00:00+00:00",
    }
    monkeypatch.setattr(ai, "load_checks", lambda: [check])

    hit = next(r for r in run(Query(text="Riemann zeta function zeros", limit=5)).records
               if r.source.id == "anthropic-formal-math/zeta23")

    assert hit.ai_origin.mathcite_build == Status.passed
    assert hit.ai_origin.mathcite_build_detail.startswith("2026-12-09: lake build")


def test_missing_catalog_is_data_not_an_exception():
    missing = dataclasses.replace(
        ai.ADAPTER, local_search=lambda q: ai.search_catalog(q, path=Path("/nonexistent/catalog.json"))
    )
    result = asyncio.run(run_adapter(missing, Query(text="anything"), ReplayTransport({})))

    assert result.status.state == UpstreamState.error
    assert result.records == []
