"""TheoremGraph: natural-language search over Mathlib declarations, by the TheoremSearch group.

The same service as theoremsearch, https://api.theoremsearch.com, at another endpoint.
Checked against live calls on 2026-12-18 (fixtures/happy.json).

Its pairs of paper theorems and Lean declarations are not used: no endpoint gives them. With
`return=representations`, /graph/statement lists nearest neighbours by embedding, with a
similarity and no verdict; the judged pairs are only in the dataset uw-math-ai/theorem-matching.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from ...http import HttpRequest
from ...ids import mathlib_find_url
from ...schema import Kind, License, Source, SourceRecord, SourceType
from ..base import DAY, Adapter, Query, RateLimit

NAME = "theoremgraph"
_KINDS = {
    "theorem": Kind.theorem,
    "definition": Kind.definition,
    "structure": Kind.definition,
    "class": Kind.definition,
}


def build_request(query: Query) -> HttpRequest:
    return HttpRequest(
        "GET",
        "https://api.theoremsearch.com/graph/embedding",
        params={
            "query": query.text,
            "n_results": str(query.limit),
            "formality": "formal",
            # Matches the library's title, 'Mathlib_v427'. Without it the index also answers from
            # other Lean projects, whose names the Mathlib docs do not have.
            "paper_filter": "Mathlib",
        },
    )


def items(body: Any) -> list[Any]:
    return body["results"]


def to_record(item: Any, fetched_at: datetime) -> SourceRecord:
    name = item["name"]
    return SourceRecord(
        upstream=NAME,
        upstream_id=name,
        kind=_KINDS.get(item.get("kind"), Kind.other),
        statement_latex=item["body"],
        statement_text=item.get("slogan") or None,  # written by a model at TheoremSearch
        source=Source(
            type=SourceType.lean,
            id=f"mathlib4/{name}",
            # The response does not name the module, so `title` stays empty.
            url=mathlib_find_url(name),
        ),
        license=License(spdx="Apache-2.0", attribution="mathlib4 or Lean contributors (Apache-2.0)"),
        score=item.get("score"),
        fetched_at=fetched_at,
    )


ADAPTER = Adapter(
    name=NAME,
    summary="Mathlib declarations by natural-language meaning, from TheoremSearch's graph of statements.",
    description=(
        "Natural-language search over Mathlib theorems and definitions, a second index next to "
        "leansearch. Each hit is one declaration with its full name, its whole signature (never cut) and "
        "a description in words written by a model. It does not give the module. Use it with "
        "leansearch, or alone when that one is down. Does not search papers: use theoremsearch, "
        "from the same group."
    ),
    docs_url="https://www.theoremsearch.com/docs",
    covers=(SourceType.lean,),
    terms="No published terms of service or limits. Mathlib itself is Apache-2.0.",
    build_request=build_request,
    items=items,
    to_record=to_record,
    home=Path(__file__).parent,
    timeout_s=30.0,
    rate_limit=RateLimit(min_interval_s=1.0),
    cache_ttl_s=7 * DAY,  # the index holds Mathlib releases, so it changes slowly
    notes=(
        "Indexed from Mathlib releases, not from its latest state: v4.27 whole, and what v4.28 and "
        "v4.29 added (seen 2026-12-18).",
        "Its Mathlib includes what Mathlib builds on, Lean's own Nat.add_comm for one, and does not say "
        "which is which: the card's package reads mathlib4 for both.",
        "The description is model-written by TheoremSearch, not taken from Mathlib.",
        "A search takes 2 to 5 s, sometimes over 10 s.",
        "It ranks by embedding similarity alone. On the 30 benchmark theorems the right name was in the "
        "first 3 for 25 of them and in the first 5 for 29 (leansearch: 28 and 29).",
    ),
)
