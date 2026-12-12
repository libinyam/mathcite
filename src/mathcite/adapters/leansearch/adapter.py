"""LeanSearch: natural-language search over Mathlib declarations.

Checked against a live call on 2026-12-09 (fixtures/happy.json).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from ...http import HttpRequest
from ...schema import Kind, License, Source, SourceRecord, SourceType
from ..base import DAY, Adapter, Query, RateLimit

NAME = "leansearch"
_KINDS = {
    "theorem": Kind.theorem,
    "lemma": Kind.lemma,
    "definition": Kind.definition,
    "abbrev": Kind.definition,
    "structure": Kind.definition,
    "class": Kind.definition,
    "inductive": Kind.definition,
}
_PACKAGES = {"Mathlib": "mathlib4"}


def build_request(query: Query) -> HttpRequest:
    return HttpRequest(
        "POST",
        "https://leansearch.net/search",
        json_body={"query": [query.text], "num_results": query.limit},
    )


def to_records(body: Any, fetched_at: datetime) -> list[SourceRecord]:
    (hits,) = body  # one result list per query string; we always send exactly one
    records = []
    for hit in hits:
        decl = hit["result"]
        name = ".".join(decl["name"])
        module = ".".join(decl["module_name"])
        package = _PACKAGES.get(decl["module_name"][0], decl["module_name"][0])
        records.append(
            SourceRecord(
                upstream=NAME,
                upstream_id=name,
                kind=_KINDS.get(decl.get("kind"), Kind.other),
                title=decl.get("informal_name") or None,  # written by LeanSearch
                statement_latex=decl["type"],
                statement_text=decl.get("informal_description") or None,  # written by LeanSearch
                source=Source(
                    type=SourceType.lean,
                    id=f"{package}/{name}",
                    title=module,
                    url=(
                        "https://leanprover-community.github.io/mathlib4_docs/"
                        f"{module.replace('.', '/')}.html#{name}"
                    ),
                ),
                license=License(spdx="Apache-2.0", attribution=f"{package} contributors (Apache-2.0)"),
                # No score: results come back reranked, not in order of `distance`,
                # so the upstream's order is the ranking and distance would mislead.
                score=None,
                fetched_at=fetched_at,
            )
        )
    return records


def cut_off(lean_type: str) -> bool:
    """Whether LeanSearch cut this type: it shortens one to 500 characters, the last three '...'.

    No whole type ends that way: Lean's and Mathlib's notations with '...' all go on after it
    (`a...b`, `a...*`). The length is not tested, because if LeanSearch lowered its limit, a cut
    type would then pass for a whole one.
    """
    return lean_type.rstrip().endswith("...")


ADAPTER = Adapter(
    name=NAME,
    summary="Mathlib declarations by natural-language meaning.",
    description=(
        "Natural-language search over Mathlib theorems and definitions. Each hit is one "
        "declaration with its full name, Lean type, module, and a name and description "
        "in words written by LeanSearch. Use it to find the Lean counterpart of a "
        "statement. Does not search papers: use theoremsearch. For a Lean type or "
        "expression pattern, Loogle is more precise (not wired in yet)."
    ),
    docs_url="https://leansearch.net/",
    covers=(SourceType.lean,),
    terms="No published terms of service or limits. Mathlib itself is Apache-2.0.",
    build_request=build_request,
    to_records=to_records,
    home=Path(__file__).parent,
    timeout_s=20.0,
    rate_limit=RateLimit(min_interval_s=1.0),
    cache_ttl_s=7 * DAY,  # the Mathlib index changes slowly
    notes=(
        "The response does not say which Mathlib version was indexed, so formal.version stays empty.",
        "The informal name and description are model-written by LeanSearch, not taken from Mathlib.",
        "Results are reranked: their order is not the order of `distance`. Keep the order given.",
        "`type` is cut at 500 characters and then ends in '...'. `signature` is not a substitute: "
        "it leaves out hypotheses declared earlier in the file with `variable`.",
    ),
)
