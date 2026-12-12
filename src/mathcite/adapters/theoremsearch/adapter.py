"""TheoremSearch: theorem statements from arXiv papers, ProofWiki and the Stacks Project.

THE REFERENCE ADAPTER. To add an upstream, copy this directory and follow AGENT.md.

Checked against a live call on 2026-12-09 (fixtures/happy.json) and the
service's OpenAPI document, https://api.theoremsearch.com/openapi.json.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from ...http import HttpRequest
from ...schema import Kind, License, Source, SourceRecord, SourceType
from ..base import DAY, Adapter, Query, RateLimit

NAME = "theoremsearch"
_KINDS = {kind.value: kind for kind in Kind}
_ARXIV_ID = re.compile(r"^(?P<id>.+?)(?P<version>v\d+)?$")


def build_request(query: Query) -> HttpRequest:
    # The API also takes filters (sources, authors, types, tags, year_range);
    # add them here when the pipeline starts passing them.
    return HttpRequest(
        "POST",
        "https://api.theoremsearch.com/search",
        json_body={"query": query.text, "n_results": query.limit},
    )


def to_records(body: Any, fetched_at: datetime) -> list[SourceRecord]:
    records = []
    for item in body["theorems"]:
        paper = item.get("paper") or {}
        # `label` has been null. `name` holds the theorem number for papers
        # ("Theorem 1.1") and the page title for ProofWiki.
        name = item.get("name") or item.get("label")
        source = _source(paper, name)
        records.append(
            SourceRecord(
                upstream=NAME,
                upstream_id=str(item["theorem_id"]),
                kind=_KINDS.get((item.get("theorem_type") or "").lower(), Kind.other),
                title=name if paper.get("source") == "ProofWiki" else None,
                statement_latex=item["body"],
                statement_text=item.get("slogan") or None,
                source=source,
                # The response does not say which license each paper uses.
                license=License(spdx=None, attribution=_attribution(source)),
                score=item.get("score"),
                fetched_at=fetched_at,
            )
        )
    return records


def _source(paper: dict[str, Any], name: str | None) -> Source:
    url: str | None = paper.get("link")
    authors: list[str] = paper.get("authors") or []
    year: int | None = paper.get("year")
    origin = paper.get("source")
    if origin == "arXiv":
        raw_id = str(paper["paper_id"])
        match = _ARXIV_ID.match(raw_id)
        return Source(
            type=SourceType.arxiv,
            id=match["id"] if match else raw_id,
            version=match["version"] if match else None,
            label=name,
            title=paper.get("title"),
            url=url,
            authors=authors,
            year=year,
        )
    if origin == "ProofWiki":
        # paper_id is "proofwiki" for every page; the page itself is in the link.
        page = (url or "").rpartition("/wiki/")[2] or (name or "").replace(" ", "_")
        return Source(
            type=SourceType.wiki, id=f"proofwiki/{page}", title="ProofWiki", url=url, authors=authors, year=year
        )
    # Stacks Project hits have not been seen live yet: keep the upstream's naming.
    return Source(
        type=SourceType.wiki,
        id=f"{origin}/{paper.get('paper_id')}",
        label=name,
        title=paper.get("title"),
        url=url,
        authors=authors,
        year=year,
    )


def _attribution(source: Source) -> str:
    parts = [", ".join(source.authors)] if source.authors else []
    if source.title:
        parts.append(f'"{source.title}"')
    if source.year:
        parts.append(str(source.year))
    if source.type == SourceType.arxiv:
        parts.append(f"arXiv:{source.id}{source.version or ''}")
    return ", ".join(parts)


ADAPTER = Adapter(
    name=NAME,
    summary="Theorem statements from arXiv papers (about 9.2 million), ProofWiki and the Stacks Project.",
    description=(
        "Natural-language search over single theorem statements extracted from arXiv "
        "papers, ProofWiki and the Stacks Project. Each hit is one numbered statement "
        "(e.g. 'Theorem 1.1') with its LaTeX body, a one-line slogan written by "
        "TheoremSearch, and the paper's metadata. Does not search Lean or Mathlib: use "
        "leansearch. Does not cover journals or textbooks."
    ),
    docs_url="https://theoremsearch.com",
    covers=(SourceType.arxiv, SourceType.wiki),
    terms=(
        "No published terms of service or limits. Papers come under their own licenses, "
        "including arXiv's default non-exclusive license, which allows no reuse beyond "
        "quotation (seen 2026-12-09: 1703.00771 and 0910.4921); the response does not give the "
        "license, so cards leave it empty. arXiv's abstract or HTML page states it."
    ),
    build_request=build_request,
    to_records=to_records,
    home=Path(__file__).parent,
    timeout_s=30.0,
    rate_limit=RateLimit(min_interval_s=1.0),
    cache_ttl_s=7 * DAY,  # the index changes slowly and a search takes about 10 s
    notes=(
        "A search takes about 10 s.",
        "Statements are copied as written: macros are not expanded, and a leading \\cite "
        "marks a result the paper quotes from elsewhere.",
        "`label` is null in responses; the theorem number is in `name`.",
        "ProofWiki hits: `name` is the page title, `paper_id` is always 'proofwiki', the page is in `link`.",
        "ProofWiki statements can lose words in extraction (seen: an 'iff' missing), so check them.",
    ),
)
