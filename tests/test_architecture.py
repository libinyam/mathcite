"""Architectural invariants, checked as tests so every contributor and coding agent runs them.

These pin the boundaries described in AGENT.md:
- Adapters are pure functions (no network, disk, database or environment access).
- The package stays Zero-LLM (no model or embedding SDKs).
- Every schema model rejects unknown fields (`extra="forbid"`).
- Recorded fixtures carry no credentials or headers, match `synthetic-` naming, and stay trimmed.
- Slice bounds never use `.find()` / `.rfind()` directly (a miss returns -1 and slices to the end).
- What an adapter says to agents reaches them, in list_upstreams (#55).
- No upstream's answer, and no local source's data, makes run_adapter raise (#56).
- Every field of a card names the record it came from, with that record's time (#57).
- Content that others wrote is listed in THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import inspect
import json
import re
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import BaseModel

from mathcite import schema
from mathcite.adapters import ADAPTERS, Adapter, Query, run_adapter
from mathcite.http import HttpResponse, ReplayTransport
from mathcite.pipeline.merge import build_cards
from mathcite.render import render_upstream_list
from mathcite.schema import Card, SourceRecord, UpstreamState
from mathcite.testing import replay

ROOT = Path(__file__).parents[1]
SRC = ROOT / "src" / "mathcite"
ADAPTERS_DIR = SRC / "adapters"
VERIFY_FIXTURES = SRC / "verify" / "fixtures"

FORBIDDEN_IN_ADAPTERS = frozenset(
    {"aiohttp", "httpx", "os", "requests", "socket", "sqlite3", "subprocess", "urllib"}
)
FORBIDDEN_IO_CALLS = frozenset({"open", "read_bytes", "read_text", "write_bytes", "write_text"})
FORBIDDEN_LLM_PACKAGES = frozenset(
    {
        "anthropic",
        "google",
        "langchain",
        "litellm",
        "llama_index",
        "openai",
        "sentence_transformers",
        "tiktoken",
        "torch",
        "transformers",
    }
)
UNTRIMMED_HTML_MARKERS = ("ltx_page_main", "<footer", "<nav")
MAX_VERIFY_FIXTURE_BYTES = 100 * 1024


def _imported_roots(tree: ast.AST) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".", 1)[0])
    return roots


def _imports_cache(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and "cache" in node.module.split("."):
            return True
    return False


def test_adapters_are_pure_and_touch_no_network_disk_or_env():
    local_homes = {a.home for a in ADAPTERS.values() if a.is_local}
    for path in sorted(ADAPTERS_DIR.glob("*/adapter.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(ROOT)
        bad_imports = _imported_roots(tree) & FORBIDDEN_IN_ADAPTERS
        assert not bad_imports, f"{rel} imports IO/env module(s) {sorted(bad_imports)}; keep IO in http.py"
        assert not _imports_cache(tree), f"{rel} imports cache; caching belongs in run_adapter"

        if path.parent in local_homes:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else node.func.attr
                if isinstance(node.func, ast.Attribute)
                else None
            )
            assert name not in FORBIDDEN_IO_CALLS, (
                f"{rel}:{node.lineno} calls {name}(); remote adapters must be pure functions"
            )


def test_codebase_stays_zero_llm():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = pyproject["project"]["dependencies"]
    dep_names = {
        d.split(">", 1)[0].split("<", 1)[0].split("=", 1)[0].strip().replace("-", "_") for d in deps
    }
    assert not (dep_names & FORBIDDEN_LLM_PACKAGES), f"LLM/embedding dependency in pyproject.toml: {dep_names}"

    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        bad = _imported_roots(tree) & FORBIDDEN_LLM_PACKAGES
        assert not bad, f"{path.relative_to(ROOT)} imports LLM/embedding SDK {sorted(bad)}"


def test_every_registered_adapter_fulfills_the_adapter_contract():
    assert ADAPTERS, "no adapters registered"
    for key, adapter in ADAPTERS.items():
        assert key == adapter.name
        assert (adapter.build_request is None) != (adapter.local_search is None), adapter.name
        assert adapter.summary.strip(), f"{adapter.name}: missing summary"
        assert adapter.terms.strip(), f"{adapter.name}: missing terms/license note"
        assert adapter.docs_url.startswith("https://"), f"{adapter.name}: docs_url must be an https URL"
        assert adapter.covers, f"{adapter.name}: covers is empty"
        assert (adapter.home / "test_adapter.py").is_file(), f"{adapter.name}: missing test_adapter.py"
        if not adapter.is_local:
            assert (adapter.fixtures_dir / "happy.json").is_file(), f"{adapter.name}: missing happy.json fixture"


# Fields that only tell the code what to do. One with something to say to agents does not belong here:
# it goes in render._upstream_lines and in the sentence of AGENT.md that the test below reads.
NOT_FOR_AGENTS = frozenset(
    {
        "auth", "build_request", "cache_ttl_s", "fixtures_subdir", "home", "is_rate_limited", "items",
        "local_search", "read_quota", "read_remark", "timeout_s", "to_record", "url_env",
    }
)


def _as_shown(adapter: Adapter, field: str) -> list[str]:
    """What list_upstreams has to contain for this field."""
    value = getattr(adapter, field)
    if field == "rate_limit":
        pace, per_day = value.min_interval_s, value.per_day
        return [f"every {pace:g} s"] * bool(pace) + [f"{per_day} requests a day"] * bool(per_day)
    return [value] if isinstance(value, str) else list(value)


def test_list_upstreams_shows_agents_what_agent_md_says_it_does():
    sentence = re.search(r"其中 (.+?) 会经 `list_upstreams`", (ROOT / "AGENT.md").read_text(encoding="utf-8"))
    assert sentence, "AGENT.md no longer says which Adapter fields list_upstreams shows"
    shown = set(re.findall(r"`(\w+)`", sentence[1]))
    fields = {field.name for field in dataclasses.fields(Adapter)}
    assert shown.isdisjoint(NOT_FOR_AGENTS)
    assert shown | NOT_FOR_AGENTS == fields, "say in AGENT.md that agents see it, or list it in NOT_FOR_AGENTS"

    blocks = render_upstream_list(None).split("\n\n")
    for adapter in ADAPTERS.values():
        [block] = [b for b in blocks if b.startswith(f"**{adapter.name}**")]
        for field in shown:
            for text in _as_shown(adapter, field):
                assert text in block, f"list_upstreams leaves out {adapter.name}'s {field}: {text!r}"


ODD_BODIES = (
    None, "", "<html>busy</html>", 7, True, [], [None], [[]], [[None]], {}, {"error": None}, {"error": 5},
    {"error": {"message": "x"}}, {"items": None}, {"items": [None]},
)


class _Answers:
    """A transport that always gives this answer."""

    def __init__(self, status: int, body: object) -> None:
        self.response = HttpResponse(status, body, datetime(2026, 12, 18, tzinfo=UTC))

    async def send(self, adapter, request):
        return self.response


@pytest.mark.parametrize("name", [a.name for a in ADAPTERS.values() if not a.is_local])
def test_no_answer_of_an_upstream_makes_run_adapter_raise(name):
    for status in (200, 400, 403, 429, 500):
        for body in ODD_BODIES:
            result = asyncio.run(run_adapter(ADAPTERS[name], Query(text="x"), _Answers(status, body)))
            assert result.records == []
            assert status == 200 or result.status.state != UpstreamState.ok, (status, body)


@pytest.mark.parametrize("name", [a.name for a in ADAPTERS.values() if a.is_local])
@pytest.mark.parametrize("error", [OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError])
def test_no_error_in_a_local_source_makes_run_adapter_raise(name, error):
    def fails(query: Query) -> HttpResponse:
        raise error("broken")

    adapter = dataclasses.replace(ADAPTERS[name], local_search=fails)
    result = asyncio.run(run_adapter(adapter, Query(text="x"), ReplayTransport({})))

    assert (result.records, result.status.state) == ([], UpstreamState.error)
    assert error.__name__ in (result.status.detail or "")


@pytest.mark.parametrize("ending", ["", " ..."])  # "..." is how LeanSearch marks a type it cut
@pytest.mark.parametrize("name", [a.name for a in ADAPTERS.values() if not a.is_local])
def test_every_field_of_a_card_names_the_record_it_came_from(name, ending):
    copied = set(Card.model_fields) & set(SourceRecord.model_fields)
    for found in replay(ADAPTERS[name], "happy").records:
        first = found.model_copy(update={"statement_latex": found.statement_latex + ending})
        # The same result from another upstream, fetched at another time, that says all of it differently.
        second = found.model_copy(
            update={
                "upstream": "second",
                "fetched_at": found.fetched_at + timedelta(days=1),
                "statement_latex": f"{found.statement_latex} (second)",
                "statement_text": "second",
                "title": "second",
            }
        )
        records = {(r.upstream, r.fetched_at): r for r in (first, second)}
        for card in build_cards([first, second]):
            filled = {field for field in copied if getattr(card, field) not in (None, [])}
            assert {p.field for p in card.provenance} == filled
            for p in card.provenance:
                record = records.get((p.upstream, p.fetched_at))
                assert record is not None, f"{p.field}: no record is from {p.upstream} at {p.fetched_at}"
                assert getattr(record, p.field) == getattr(card, p.field), p.field


def test_every_schema_model_forbids_unknown_fields():
    models = [
        obj
        for _, obj in inspect.getmembers(schema, inspect.isclass)
        if issubclass(obj, BaseModel) and obj is not BaseModel
    ]
    assert models
    for model in models:
        assert model.model_config.get("extra") == "forbid", (
            f"schema.{model.__name__} must inherit _Model (extra='forbid')"
        )


def test_fixtures_carry_no_credentials_follow_synthetic_naming_and_stay_trimmed():
    auth_params = {a.auth.param for a in ADAPTERS.values() if a.auth is not None}
    fixtures = sorted(SRC.rglob("fixtures/**/*.json"))
    assert fixtures
    for path in fixtures:
        rel = path.relative_to(ROOT)
        data = json.loads(path.read_text(encoding="utf-8"))
        is_synthetic_name = path.name.startswith("synthetic-")
        assert bool(data.get("synthetic")) is is_synthetic_name, (
            f"{rel}: filename prefix 'synthetic-' and JSON field 'synthetic' must agree"
        )
        for call in data.get("calls", []):
            req = call.get("req", {})
            assert "headers" not in req, f"{rel}: recorded request must not store headers"
            leaked = set((req.get("params") or {}).keys()) & auth_params
            assert not leaked, f"{rel}: recorded request contains credential parameter {sorted(leaked)}"

        if VERIFY_FIXTURES in path.parents:
            size = path.stat().st_size
            assert size <= MAX_VERIFY_FIXTURE_BYTES, (
                f"{rel} is {size} bytes (> {MAX_VERIFY_FIXTURE_BYTES}); trim the page before committing"
            )
            for call in data.get("calls", []):
                body = call.get("res", {}).get("body")
                if isinstance(body, str):
                    for marker in UNTRIMMED_HTML_MARKERS:
                        assert marker not in body, f"{rel} still contains untrimmed page wrapper {marker!r}"


def _is_find_call(node: ast.AST | None) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"find", "rfind"}
    )


def test_no_find_index_is_used_directly_as_a_slice_bound():
    for folder in (SRC, ROOT / "scripts"):
        for path in sorted(folder.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
                    assert not _is_find_call(node.slice.lower) and not _is_find_call(node.slice.upper), (
                        f"{path.relative_to(ROOT)}:{node.lineno} uses .find() directly as a slice bound; "
                        "check >= 0 first because -1 slices to the penultimate character"
                    )


# --- third-party content ----------------------------------------------------------


def test_third_party_content_is_listed_in_the_notices():
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    recorded = {p for p in SRC.rglob("fixtures/**/*.json") if not p.name.startswith("synthetic-")}
    upstreams = {p.relative_to(SRC).as_posix().partition("/fixtures/")[0] for p in recorded}
    pins = re.findall(r'^commit = "(\w+)"', (SRC / "ai_results" / "manifest.toml").read_text(encoding="utf-8"), re.M)

    assert "verify" in upstreams and pins
    assert [u for u in sorted(upstreams) if f"`{u}/fixtures/" not in notices] == []
    assert [commit for commit in pins if commit not in notices] == []
