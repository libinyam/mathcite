"""AI-produced results from pinned GitHub repositories: openai/math, anthropics/formal-math, google/gemini-math.

A LOCAL source. Nothing is fetched at query time: the repositories are read
once, at the commits pinned in ai_results/manifest.toml, into
ai_results/catalog.json (`mathcite ingest-ai-results`), and this adapter
searches that file. A pin moves only by re-running the ingestion and committing
the new catalog, so every card names the exact commit it came from.

Search is plain keyword overlap over titles, abstracts, statements and Lean
names: good enough for a few hundred entries, to be replaced when the
pipeline gets a shared retriever.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any

from ...ai_results.check import load_checks
from ...ai_results.ingest import CATALOG_PATH
from ...http import HttpResponse
from ...schema import AiOrigin, Formal, FormalMatch, License, Source, SourceRecord, SourceType
from ..base import Adapter, Query

NAME = "ai_results"
PRODUCER_LINK = (
    "the producer's own files link this declaration to the result; mathcite has not "
    "compared the Lean statement with the paper"
)
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "a an and are as at be by every for from has have in is it its of on or that the then "
    "there this to with which we our any all each no not if".split()
)


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1}


@cache
def _catalog(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _score(entry: dict[str, Any], terms: set[str]) -> float:
    source = entry["source"]
    heading = _words(" ".join(filter(None, [entry.get("title"), source.get("title")])))
    body = _words(" ".join(filter(None, [entry["statement_latex"], entry.get("statement_text")])))
    lean = _words(
        " ".join(f"{f['name']} {f.get('type_signature', '')}" for f in entry.get("formal", []))
    )
    return 3 * len(terms & heading) + len(terms & body) + len(terms & lean)


def search_catalog(query: Query, path: Path = CATALOG_PATH) -> HttpResponse:
    """Rank catalog entries against the query; attach any build check mathcite has recorded."""
    catalog = _catalog(path)
    terms = _words(query.text)
    checks = {(c["repo"], c["commit"], c["path"]): c for c in load_checks()}
    scored = []
    for position, entry in enumerate(catalog["entries"]):
        origin = entry["ai_origin"]
        if query.formal_only and origin["claim_status"] != "formal":
            continue
        score = _score(entry, terms)
        if score > 0:
            scored.append((-score, position, entry))
    scored.sort(key=lambda item: item[:2])
    hits = []
    for negative, _, entry in scored[: query.limit]:
        origin = entry["ai_origin"]
        check = checks.get((origin["repo"], origin["commit"], origin["path"]))
        hits.append({**entry, "score": -negative, "check": check})
    return HttpResponse(200, {"entries": hits}, datetime.fromisoformat(catalog["read_at"]))


def _evidence(scope: dict[str, Any] | None) -> str:
    if not scope:
        return PRODUCER_LINK
    return (
        f"the producer's note {scope['note']} lists this declaration for a family of "
        f"{scope['papers']} papers without saying which paper it formalizes; mathcite has not "
        "compared the Lean statement with this paper"
    )


def _formal(item: dict[str, Any], origin: dict[str, Any], evidence: str) -> Formal:
    url = None
    if item.get("file"):
        url = f"https://{origin['repo']}/blob/{origin['commit']}/{item['file']}"
    return Formal(
        name=item["name"],
        package=item["package"],
        version=origin["commit"],
        type_signature=item.get("type_signature"),
        url=url,
        match=FormalMatch.candidate,
        match_evidence=evidence,
    )


def to_records(body: Any, fetched_at: datetime) -> list[SourceRecord]:
    records = []
    for entry in body["entries"]:
        origin = dict(entry["ai_origin"])
        check = entry.get("check")
        if check:  # only a build mathcite ran can say passed or failed
            origin["mathcite_build"] = check["status"]
            origin["mathcite_build_detail"] = f"{check['checked_at'][:10]}: {check['detail']}"
        records.append(
            SourceRecord(
                upstream=NAME,
                upstream_id=entry["source"]["id"],
                kind=entry["kind"],
                title=entry.get("title"),
                statement_latex=entry["statement_latex"],
                statement_text=entry.get("statement_text"),
                source=Source(**entry["source"]),
                license=License(**entry["license"]),
                formal=[
                    _formal(item, entry["ai_origin"], _evidence(entry.get("formal_scope")))
                    for item in entry.get("formal", [])
                ],
                score=entry.get("score"),
                fetched_at=fetched_at,
                ai_origin=AiOrigin(**origin),
            )
        )
    return records


ADAPTER = Adapter(
    name=NAME,
    summary="AI-produced results published by OpenAI, Anthropic and Google, read from their repositories at pinned commits.",
    description=(
        "Searches results that AI systems produced and their makers published on GitHub: "
        "openai/math (manuscripts, many with Lean proofs), anthropics/formal-math (Lean "
        "projects with papers) and google/gemini-math (papers, two with Lean). Each card says "
        "who produced the result and what backs it: 'formal' (the producer publishes a Lean proof "
        "it says has no sorry), 'paper' (a manuscript only) or 'claim'. These are new, mostly "
        "unrefereed results: treat them as claims to check, never as established theorems. "
        "Answers from a local catalog, so it is fast and works offline. For established results "
        "use theoremsearch (papers) or leansearch (Mathlib); for other AI-assisted preprints use "
        "hexagon."
    ),
    docs_url="https://github.com/libinyam/mathcite/blob/main/src/mathcite/ai_results/manifest.toml",
    covers=(SourceType.preprint,),
    terms=(
        "All three repositories are Apache-2.0. Cards carry the producer as attribution and the "
        "pinned commit. OpenAI's README says unformalized results may have issues."
    ),
    build_request=None,
    to_records=to_records,
    home=Path(__file__).parent,
    local_search=search_catalog,
    notes=(
        "Local: answers from ai_results/catalog.json, read at the commits in manifest.toml; "
        "new results appear only after the catalog is rebuilt.",
        "'formal' is the producer's statement. mathcite has built none of these proofs yet: "
        "ai_origin.mathcite_build stays 'unverified' until `mathcite check-ai-formal` runs.",
        "Lean declarations are linked by the producer's own files (comparator configurations, "
        "lean/docs), so each is marked match 'candidate'.",
        "openai/math entries are whole manuscripts: the statement is the abstract from "
        "CONTENTS.md, or only the title for manuscripts CONTENTS.md does not list yet.",
        "Keyword search, not semantic: use the words of the result's name.",
    ),
)
