"""MathOverflow and Mathematics Stack Exchange, through the official Stack Exchange API.

One adapter per site, built by make_adapter. Checked against a live call on
2026-12-09 (fixtures/<site>/happy.json).

Posts are CC BY-SA (2.5, 3.0 or 4.0 by posting date, given per post in
`content_license`). Every card carries the site, a link to the post and the
author, so anyone quoting it can attribute it. Answers are posts of their own:
each keeps its own author, link and license.

The answers come in the same request as the questions, through a custom filter
(below), so they cost no extra quota.
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ...http import HttpRequest, HttpResponse
from ...schema import Answer, Kind, License, Source, SourceRecord, SourceType
from ..base import Adapter, Auth, Query, RateLimit

_THROTTLE_ERROR_ID = 502  # "throttle_violation"

# Filters are immutable and never expire. This one is `withbody` plus each question's
# answers, made on 2026-12-09 with
#   GET /2.3/filters/create?base=withbody&unsafe=false&include=question.answers;
#       answer.body;answer.link;answer.score;answer.is_accepted;answer.owner;
#       answer.content_license;answer.answer_id;answer.creation_date
_FILTER = "!2vHqlW)1idY*y*4O4HFN67xU7kblcTDBiswJllF7ae"
_ANSWERS_KEPT = 2


class _TextExtractor(HTMLParser):
    _BREAK_AFTER = frozenset({"p", "pre", "blockquote", "ul", "ol", "h1", "h2", "h3", "h4", "hr"})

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


def _author(post: dict[str, Any]) -> tuple[str | None, str | None]:
    owner = post.get("owner") or {}
    return html.unescape(owner.get("display_name", "")) or None, owner.get("link")


def _year(post: dict[str, Any]) -> int | None:
    created = post.get("creation_date")
    return datetime.fromtimestamp(created, UTC).year if created else None


def _attribution(what: str, author: str | None, author_link: str | None, site_label: str, post: dict[str, Any]) -> str:
    text = f"{what} by {author or 'unknown author'}"
    if author_link:
        text += f" ({author_link})"
    text += f", {site_label}, {post['link']}"
    if post.get("content_license"):
        text += f", {post['content_license']}"
    return text


def top_answers(answers: list[dict[str, Any]], keep: int = _ANSWERS_KEPT) -> list[dict[str, Any]]:
    """The accepted answer first, then the highest-scored. A downvoted answer is left out
    unless the asker accepted it."""
    usable = [a for a in answers if a.get("is_accepted") or (a.get("score") or 0) >= 0]
    usable.sort(key=lambda a: (not a.get("is_accepted"), -(a.get("score") or 0)))
    return usable[:keep]


def make_adapter(name: str, site: str, site_label: str) -> Adapter:
    def build_request(query: Query) -> HttpRequest:
        params = {
            "order": "desc",
            "sort": "relevance",
            "q": query.text,
            "site": site,
            "pagesize": str(query.limit),
            "filter": _FILTER,
        }
        if query.tags:
            params["tagged"] = ";".join(query.tags)
        if query.accepted_only:
            params["accepted"] = "True"
        return HttpRequest("GET", "https://api.stackexchange.com/2.3/search/advanced", params=params)

    def to_answer(post: dict[str, Any], title: str) -> Answer:
        author, author_link = _author(post)
        return Answer(
            id=f"{name}/{post['answer_id']}",
            url=post.get("link"),
            text=html_to_text(post.get("body", "")),
            authors=[author] if author else [],
            year=_year(post),
            score=post.get("score"),
            accepted=bool(post.get("is_accepted")),
            license=License(
                spdx=_spdx(post.get("content_license")),
                attribution=_attribution(f'Answer to "{title}"', author, author_link, site_label, post),
            ),
        )

    def to_records(body: Any, fetched_at: datetime) -> list[SourceRecord]:
        records = []
        for item in body["items"]:
            author, author_link = _author(item)
            title = html.unescape(item["title"])
            attribution = _attribution(f'"{title}"', author, author_link, site_label, item)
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
                        year=_year(item),
                    ),
                    license=License(spdx=_spdx(item.get("content_license")), attribution=attribution),
                    score=item.get("score"),
                    fetched_at=fetched_at,
                    answers=[to_answer(a, title) for a in top_answers(item.get("answers") or [])],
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
            "author and its CC BY-SA license, with up to two answers (the accepted one, then "
            "the highest-scored) as posted, each with its own author and license. Use it for "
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
            "Answers come in the same request through a custom filter: no extra quota, but a "
            "question with many answers makes a large response. Up to two are kept: the accepted "
            "one, then the highest-scored; a downvoted answer is kept only if accepted.",
            "Answer text is the post as written, not a summary.",
            "search/advanced sometimes leaves out a question's content_license, whatever the "
            "filter (seen 2026-12-09 on older CC BY-SA 3.0 posts, e.g. mathoverflow 89670, which "
            "/questions does return); the card's spdx then stays empty, not guessed from the date.",
        ),
        fixtures_subdir=name,
    )


MATHOVERFLOW = make_adapter("mathoverflow", "mathoverflow", "MathOverflow")
MATH_SE = make_adapter("math-se", "math", "Mathematics Stack Exchange")
