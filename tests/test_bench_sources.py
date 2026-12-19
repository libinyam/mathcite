"""Benchmark sources: every entry links to the Mathlib docs page of its first Lean name. No network."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mathcite import bench
from mathcite.http import HttpRequest, HttpResponse

BENCH = Path(__file__).resolve().parent.parent / "bench"
PAGE = "https://leanprover-community.github.io/mathlib4_docs/Mathlib/Topology/MetricSpace/Contracting.html"


def entry(entry_id: str, name: str, module: str = "Mathlib.Topology.MetricSpace.Contracting") -> dict[str, Any]:
    return {"id": entry_id, "expected": {"lean": [name], "source": bench.mathlib_source(name, module)}}


def test_every_entry_links_to_its_first_lean_name():
    entries = bench.all_entries(BENCH)
    assert len(entries) == 100
    problems = [p for e in entries for p in bench.source_problems(e)]
    assert problems == []
    for e in entries:
        assert e["expected"]["source"]["id"] == "mathlib4/" + e["expected"]["lean"][0]


def test_a_source_is_the_docs_page_with_the_name_as_anchor():
    source = bench.mathlib_source("ContractingWith.fixedPoint_unique", "Mathlib.Topology.MetricSpace.Contracting")
    assert source["url"] == PAGE + "#ContractingWith.fixedPoint_unique"


def test_a_source_that_does_not_match_its_entry_is_reported():
    wrong = entry("an-001", "ContractingWith.fixedPoint_unique")
    wrong["expected"]["lean"] = ["ContractingWith.fixedPoint_isFixedPt"]
    assert any("not in expected.lean" in p for p in bench.source_problems(wrong))
    moved = entry("an-002", "ContractingWith.fixedPoint_unique")
    moved["expected"]["source"]["url"] = PAGE.replace("Contracting", "Lipschitz") + "#ContractingWith.fixedPoint_unique"
    assert any("not the docs page" in p for p in bench.source_problems(moved))
    assert bench.source_problems({"id": "an-003", "expected": {"lean": ["x"], "source": None}}) == ["an-003: no source"]


class Pages:
    """Answers each page from a dict; a missing page is a 404. Counts the requests."""

    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.asked: list[str] = []

    async def send(self, adapter: Any, request: HttpRequest) -> HttpResponse:
        self.asked.append(request.url)
        body = self.pages.get(request.url)
        return HttpResponse(200 if body is not None else 404, body or "Not Found", datetime.now(UTC))


def test_check_sources_opens_each_page_once_and_finds_the_declarations():
    html = '<div class="decl" id="ContractingWith.fixedPoint_unique"><div class="decl_header"></div></div>'
    transport = Pages({PAGE: html})
    entries = [
        entry("an-001", "ContractingWith.fixedPoint_unique"),
        entry("an-002", "ContractingWith.fixedPoint_isFixedPt"),
        entry("an-003", "Foo.bar", module="Mathlib.Nowhere"),
    ]
    problems = bench.check_sources(entries, transport)
    assert sorted(transport.asked) == sorted({PAGE, bench.page_url("Mathlib.Nowhere")})
    assert problems == [
        f"an-002: {PAGE} has no declaration ContractingWith.fixedPoint_isFixedPt",
        f"an-003: {bench.page_url('Mathlib.Nowhere')} answered HTTP 404",
    ]
