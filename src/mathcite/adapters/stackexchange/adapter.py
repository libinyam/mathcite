"""MathOverflow and Mathematics Stack Exchange, through the official Stack Exchange API.

One adapter per site, built by make_adapter. Checked against a live call on
2026-12-09 (fixtures/<site>/happy.json).

Posts are CC BY-SA (2.5, 3.0 or 4.0 by posting date, given per post in
`content_license`). Every card carries the site, a link to the post and the
author, so anyone quoting it can attribute it.
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ...http import HttpRequest, HttpResponse
from ...schema import Kind, License, Source, SourceRecord, SourceType
from ..base import Adapter, Auth, Query, RateLimit

_THROTTLE_ERROR_ID = 502  # "throttle_violation"


class _TextExtractor(HTMLParser):
    _BREAK_AFTER = {"p", "pre", "blockquote", "ul", "ol", "h1", "h2", "h3", "h4", "hr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BREAK_AFTER:
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(fragment: str) -> str:
    """Post HTML to plain text. Math stays as written ($...$)."""
    parser = _TextExtractor()
    parser.feed(fragment)
    parser.close()
    return re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()


def _spdx(content_license: str | None) -> str | None:
    # "CC BY-SA 4.0" -> "CC-BY-SA-4.0"
    if not content_license:
        return None
    return re.sub(r"\s+", "-", content_license.strip())


def make_adapter(name: str, site: str, site_label: str) -> Adapter:
    def build_request(query: Query) -> HttpRequest:
        params = {
            "order": "desc",
            "sort": "relevance",
            "q": query.text,
            "site": site,
            "pagesize": str(query.limit),
            "filter": "withbody",
        }
        if query.tags:
            params["tagged"] = ";".join(query.tags)
        if query.accepted_only:
            params["accepted"] = "True"
        return HttpRequest("GET", "https://api.stackexchange.com/2.3/search/advanced", params=params)

    def to_records(body: Any, fetched_at: datetime) -> list[SourceRecord]:
        records = []
        for item in body["items"]:
            owner = item.get("owner") or {}
            author = html.unescape(owner.get("display_name", "")) or None
            title = html.unescape(item["title"])
            created = item.get("creation_date")
            attribution = f'"{title}" by {author or "unknown author"}'
            if owner.get("link"):
                attribution += f" ({owner['link']})"
            attribution += f", {site_label}, {item['link']}"
            if item.get("content_license"):
                attribution += f", {item['content_license']}"
            records.append(
                SourceRecord(
                    upstream=name,
                    upstream_id=str(item["question_id"]),
                    kind=Kind.discussion,
                    title=title,
                    statement_latex=html_to_text(item.get("body", "")),
                    source=Source(
                        type=SourceType.forum,
                        id=f"{name}/{item['question_id']}",
                        title=title,
                        url=item["link"],
                        authors=[author] if author else [],
                        year=datetime.fromtimestamp(created, UTC).year if created else None,
                    ),
                    license=License(spdx=_spdx(item.get("content_license")), attribution=attribution),
                    score=item.get("score"),
                    fetched_at=fetched_at,
                )
            )
        return records

    def is_rate_limited(response: HttpResponse) -> bool:
        body = response.body if isinstance(response.body, dict) else {}
        return response.status == 429 or body.get("error_id") == _THROTTLE_ERROR_ID

    def read_quota(body: Any) -> int | None:
        return body.get("quota_remaining") if isinstance(body, dict) else None

    return Adapter(
        name=name,
        summary=f"Questions on {site_label}, through the official Stack Exchange API.",
        description=(
            f"Search questions on {site_label} by relevance, optionally by tag or only "
            "those with an accepted answer. Each hit is one question: title, body, link, "
            "author and its CC BY-SA license. Answers are not fetched yet. Use it for "
            "research-level questions, counterexamples and 'where is this proved'; for "
            "theorem statements use theoremsearch."
        ),
        docs_url="https://api.stackexchange.com/docs/advanced-search",
        covers=(SourceType.forum,),
        terms=(
            "Content is CC BY-SA, version per post. Without a key the API allows 300 "
            "requests a day per IP (confirmed by quota_max in a live response); a free "
            "key from stackapps.com raises it. Honour `backoff`."
        ),
        build_request=build_request,
        to_records=to_records,
        home=Path(__file__).parent,
        timeout_s=15.0,
        rate_limit=RateLimit(min_interval_s=0.1, per_day=300, backoff_field="backoff"),
        auth=Auth(env="STACKEXCHANGE_KEY", param="key", required=False),
        is_rate_limited=is_rate_limited,
        read_quota=read_quota,
        notes=(
            "Bodies are HTML; math is kept as $...$ in the extracted text.",
            "Throttling comes back as HTTP 400 with error_id 502, not as 429.",
        ),
        fixtures_subdir=name,
    )


MATHOVERFLOW = make_adapter("mathoverflow", "mathoverflow", "MathOverflow")
MATH_SE = make_adapter("math-se", "math", "Mathematics Stack Exchange")
