"""Architectural invariants, checked as tests so every contributor and coding agent runs them.

These pin the boundaries described in AGENT.md:
- Adapters are pure functions (no network, disk, database or environment access).
- The package stays Zero-LLM (no model or embedding SDKs).
- Every schema model rejects unknown fields (`extra="forbid"`).
- Recorded fixtures carry no credentials or headers, match `synthetic-` naming, and stay trimmed.
- Slice bounds never use `.find()` / `.rfind()` directly (a miss returns -1 and slices to the end).
"""

from __future__ import annotations

import ast
import inspect
import json
import tomllib
from pathlib import Path

from pydantic import BaseModel

from mathcite import schema
from mathcite.adapters import ADAPTERS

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
        assert len(adapter.description.strip()) >= 100, f"{adapter.name}: description too short for agents"
        assert adapter.terms.strip(), f"{adapter.name}: missing terms/license note"
        assert adapter.docs_url.startswith("https://"), f"{adapter.name}: docs_url must be an https URL"
        assert adapter.covers, f"{adapter.name}: covers is empty"
        assert (adapter.home / "test_adapter.py").is_file(), f"{adapter.name}: missing test_adapter.py"
        if not adapter.is_local:
            assert (adapter.fixtures_dir / "happy.json").is_file(), f"{adapter.name}: missing happy.json fixture"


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
