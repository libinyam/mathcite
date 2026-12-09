"""Hexagon: an arXiv-style preprint server for AI-assisted and AI-generated mathematics.

Read through https://hexagonmath.org/api/v1/openapi.json and two responses read
with a web fetch on 2026-12-09 (the cloud machine that wrote this adapter could
not reach the site directly). The fixtures are therefore hand-written
(`synthetic-`), with the field names seen in those responses and placeholder
values. Record a real one before relying on this adapter:

    python -m mathcite record hexagon happy --query "Hirsch conjecture"
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from ...http import HttpRequest
from ...schema import AiOrigin, ClaimStatus, Kind, License, Source, SourceRecord, SourceType
from ..base import Adapter, Query, RateLimit

NAME = "hexagon"
API = "https://hexagonmath.org/api/v1/works"
_Q_MAX_BYTES = 50  # the API rejects a `q` longer than 50 UTF-8 bytes
_LICENSES = {"CC BY 4.0": "CC-BY-4.0", "CC BY-SA 4.0": "CC-BY-SA-4.0", "CC0 1.0": "CC0-1.0"}
_ID = re.compile(r"^(?:hexagon:)?(?P<id>\d{4}\.\d{5})(?P<version>v\d+)?$")


def short_query(text: str) -> str:
    """The longest run of whole leading words that fits the API's 50-byte limit."""
    out = ""
    for word in text.split():
        candidate = f"{out} {word}".strip()
        if len(candidate.encode("utf-8")) > _Q_MAX_BYTES:
            break
        out = candidate
    return out or text.encode("utf-8")[:_Q_MAX_BYTES].decode("utf-8", "ignore")


def build_request(query: Query) -> HttpRequest:
    return HttpRequest(
        "GET", API, params={"q": short_query(query.text), "limit": str(query.limit)}
    )


def _producer(tools: list[dict[str, Any]]) -> str:
    names = [" ".join(filter(None, (t.get("provider"), t.get("name"), t.get("version")))) for t in tools]
    names = [n for n in names if n]
    return "; ".join(names) if names else "not declared"


def to_records(body: Any, fetched_at: datetime) -> list[SourceRecord]:
    records = []
    for work in body["works"]:
        # Withdrawn works stay listed upstream; a withdrawn claim is not a lead to follow.
        if work.get("status", "published") != "published" or work.get("withdrawnAt"):
            continue
        match = _ID.match(work.get("id") or work["identifier"])
        version = match["version"] or (f"v{work['versionNumber']}" if work.get("versionNumber") else None)
        links = work.get("links") or {}
        authors = [a["name"] for a in work.get("authors") or [] if a.get("name")]
        published = work.get("publishedAt") or ""
        source = Source(
            type=SourceType.preprint,
            id=f"hexagon/{match['id']}",
            version=version,
            title=work.get("title"),
            url=links.get("record"),
            doi=work.get("doi"),
            authors=authors,
            year=int(published[:4]) if published[:4].isdigit() else None,
        )
        license_name = work.get("license")
        formalizations = work.get("formalizations") or []
        records.append(
            SourceRecord(
                upstream=NAME,
                upstream_id=work.get("id") or work["identifier"],
                # A work is a whole paper; its statement here is the abstract.
                kind=Kind.other,
                statement_latex=work.get("abstract") or work.get("title") or "",
                source=source,
                license=License(
                    spdx=_LICENSES.get(license_name or ""),
                    attribution=", ".join(
                        filter(None, [", ".join(authors), f'"{source.title}"', f"Hexagon hexagon:{match['id']}{version or ''}"])
                    ),
                ),
                fetched_at=fetched_at,
                ai_origin=AiOrigin(
                    producer=_producer(work.get("tools") or []),
                    contribution="result",
                    claim_status=ClaimStatus.formal if formalizations else ClaimStatus.paper,
                    formalization_urls=[f["url"] for f in formalizations if f.get("url")],
                    human_understanding=work.get("humanUnderstanding"),
                ),
            )
        )
    return records


ADAPTER = Adapter(
    name=NAME,
    summary="Hexagon (hexagonmath.org): an arXiv-style preprint server for AI-assisted and AI-generated mathematics.",
    description=(
        "Searches Hexagon, a moderated preprint server for mathematics papers written with or by "
        "AI systems, which arXiv mostly does not take. Each hit is a whole paper: title, abstract, "
        "authors or sponsor, license, the AI tools the submitter declared and how much of the work "
        "a human says they understand. Papers are not refereed and Hexagon does not require a formal "
        "proof, so treat every hit as a claim to check. `q` is matched as a phrase and limited to 50 "
        "bytes: query with a short name or key phrase ('Hirsch conjecture'), not a full statement. "
        "For the AI labs' own repositories use ai_results; for established results use theoremsearch."
    ),
    docs_url="https://hexagonmath.org/api/v1/openapi.json",
    covers=(SourceType.preprint,),
    terms=(
        "Read API is public and anonymous; no rate limit or terms of use are published. Each work "
        "carries its own license, one of CC BY 4.0, CC BY-SA 4.0 or CC0 1.0."
    ),
    build_request=build_request,
    to_records=to_records,
    home=Path(__file__).parent,
    timeout_s=20.0,
    rate_limit=RateLimit(min_interval_s=1.0),
    notes=(
        "Fixtures are hand-written from the documented shape: no live response has been recorded yet.",
        "`q` is a LIKE pattern capped at 50 bytes; a longer query is cut to its leading words.",
        "The search list leaves out `formalizations`; only the single-work endpoint has them, so "
        "list hits read 'paper' even when the work links a Palomar or Mathlib proof.",
        "Withdrawn works are dropped.",
        "There is also an arXiv-compatible Atom endpoint (/api/query) with field search and an MCP "
        "endpoint (/mcp); not used here.",
    ),
)
