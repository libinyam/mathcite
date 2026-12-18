"""Loogle: Mathlib declarations by the shape of their type.

Checked against live calls on 2026-12-18 (fixtures/) and the server's source,
https://github.com/nomeata/loogle/blob/master/server.py. Two things come with HTTP 200:
- a pattern Loogle cannot use (a syntax error, an unknown name, a search that takes too
  long): `error`, `heartbeats` and often `suggestions`;
- its backend crashing: `error` alone, "The backend process died with code 1. Restarting...".
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from ...http import HttpRequest
from ...schema import Kind, License, Source, SourceRecord, SourceType
from ..base import Adapter, Query, RateLimit, UpstreamFailure

NAME = "loogle"
_PACKAGES = {"Mathlib": "mathlib4"}
_SUGGESTIONS = 3  # it can send a hundred, the likeliest first


def build_request(query: Query) -> HttpRequest:
    # It takes no number of results: it sends the first 200, and run_adapter keeps query.limit.
    return HttpRequest("GET", "https://loogle.lean-lang.org/json", params={"q": query.text})


def items(body: Any) -> list[Any]:
    if "error" not in body:
        return body["hits"]
    if "heartbeats" not in body:
        raise UpstreamFailure(body["error"])
    return []  # it answered: the pattern is what is wrong, and read_remark says how


def read_remark(body: Any, query: Query) -> str | None:
    if "error" in body:
        remark = f"it could not use the pattern: {' '.join(body['error'].split())[:300]}"
        suggestions = [s for s in body.get("suggestions") or [] if not s.startswith("_private.")]
        if suggestions:
            remark += f"; it suggests: {' | '.join(suggestions[:_SUGGESTIONS])}"
        return remark
    if body["count"] > query.limit:
        return f"{body['count']} match in all"
    return None


def to_record(item: Any, fetched_at: datetime) -> SourceRecord:
    name, module = item["name"], item["module"]
    root = module.split(".")[0]
    package = _PACKAGES.get(root, root)
    return SourceRecord(
        upstream=NAME,
        upstream_id=name,
        kind=Kind.other,  # it does not say whether this is a theorem or a definition
        statement_latex=f"{name} {item['type'].strip()}",  # `type` is ' (x : ℝ) : 0 ≤ x ^ 2', without the name
        statement_text=item.get("doc") or None,  # the docstring in the Lean source
        source=Source(
            type=SourceType.lean,
            id=f"{package}/{name}",
            title=module,
            url=f"https://leanprover-community.github.io/mathlib4_docs/{module.replace('.', '/')}.html#{name}",
        ),
        license=License(spdx="Apache-2.0", attribution=f"{package} contributors (Apache-2.0)"),
        fetched_at=fetched_at,
    )


ADAPTER = Adapter(
    name=NAME,
    summary="Mathlib declarations by a constant, part of a name, or the shape of a type.",
    description=(
        "Exact search over the types and names of Lean and Mathlib declarations: by a constant (Real.sin), "
        "a part of the name (\"two_pi\"), a subexpression with _ or ?a for anything, or a conclusion "
        "(|- _ < _). Everything it returns matches the pattern. The order is that of the modules, basic "
        "ones first, not relevance. Use it when you know what the Lean statement looks like. It cannot "
        "read a sentence in words: use leansearch or theoremgraph for that."
    ),
    docs_url="https://loogle.lean-lang.org/",
    covers=(SourceType.lean,),
    terms=(
        "Run by the Lean FRO, whose terms of use (https://lean-lang.org/terms/, as of 2026-12-10) allow "
        "personal, non-commercial use; Loogle itself is Apache-2.0 and can be run at home. The "
        "declarations are Mathlib's and Lean's, Apache-2.0."
    ),
    build_request=build_request,
    items=items,
    to_record=to_record,
    read_remark=read_remark,
    url_env="MATHCITE_LOOGLE_URL",
    home=Path(__file__).parent,
    rate_limit=RateLimit(min_interval_s=5.0),  # no documented limit; it turns requests away when busy
    notes=(
        "It matches the pattern as written, so a general lemma is missed by a special case of it: "
        "'Differentiable ℝ _ → Continuous _' finds nothing, 'Differentiable _ _ → Continuous _' finds "
        "Differentiable.continuous (2026-12-18).",
        "Follows Mathlib closely: the service checks for a newer one every 6 hours.",
        "It does not say whether a hit is a theorem or a definition, so its cards read 'other'.",
        "It also finds Lean's own declarations (Init, Std), and leaves out generated ones such as casesOn.",
        "Set MATHCITE_LOOGLE_URL to the address of your own Loogle (http://localhost:8088) to use that instead.",
        "The format of its answers is not promised to stay as it is.",
    ),
)
