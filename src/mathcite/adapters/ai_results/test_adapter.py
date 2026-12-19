import asyncio
import dataclasses
import json
from pathlib import Path

import pytest

from mathcite.adapters.ai_results import adapter as ai
from mathcite.adapters.base import Query, run_adapter
from mathcite.ai_results.ingest import CATALOG_FORMAT, CATALOG_PATH, load_manifest
from mathcite.http import ReplayTransport
from mathcite.schema import ClaimStatus, FormalMatch, SourceType, UpstreamState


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


def run_with_catalog(path: Path):
    adapter = dataclasses.replace(ai.ADAPTER, local_search=lambda q: ai.search_catalog(q, path=path))
    return asyncio.run(run_adapter(adapter, Query(text="anything"), ReplayTransport({})))


def test_missing_catalog_is_data_not_an_exception():
    result = run_with_catalog(Path("/nonexistent/catalog.json"))

    assert result.status.state == UpstreamState.error
    assert result.status.detail.startswith("cannot read its local data (FileNotFoundError: ")
    assert result.records == []


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b"{bad", "JSONDecodeError"),  # cut short, or not JSON
        (b"\xff\xfe", "UnicodeDecodeError"),
        (b"{}", "KeyError: 'entries'"),  # another format
        (b"[]", "TypeError"),
        (b'{"entries": [{}], "read_at": "2026-12-09T00:00:00+00:00"}', "KeyError: 'ai_origin'"),
        (b'{"entries": []}', "KeyError: 'read_at'"),
        (b'{"entries": [], "read_at": "yesterday"}', "ValueError"),
    ],
)
def test_broken_catalog_is_data_not_an_exception(tmp_path, content, problem):
    path = tmp_path / "catalog.json"
    path.write_bytes(content)

    result = run_with_catalog(path)

    assert result.status.state == UpstreamState.error
    assert result.status.detail.startswith(f"cannot read its local data ({problem}")
    assert result.records == []
