"""Where an arXiv paper was published, as zbMATH Open lists it: journal or book, DOI, MSC codes.

Not a check, but looked up together with one: verify_source is what an agent calls before
citing a paper, and that is when the published version matters. The search tools do not ask,
since an answer takes 4 to 18 s. They show what an earlier look-up found (`with_kept`).

The REST API (https://api.zbmath.org/v1/) needs no key. Its terms
(https://static.zbmath.org/legal/api-terms-and-conditions.html) put the data under CC BY-SA 4.0
and ask for a reasonable rate, without a number. Reviews and summaries are not taken. The website
zbmath.org turns AI crawlers away in its robots.txt: cards link to it, nothing here reads it.

Measured on 2026-12-19, on 230 arXiv papers from the benchmark: 196 found, 117 with a published
version and 102 with its DOI. arXiv's own records name one for 54. Where both give a
DOI they agree on 33 of 34, and the other one is wrong on arXiv.

What the answers are like:

- No hit is HTTP 404, with a JSON body that says so.
- `database` "arXiv" is the preprint itself, not a published version.
- A paper can have several: a conference version, then the journal's.
- A volume of collected papers is linked to the arXiv number of each paper in it. It has editors
  and no authors, a book that grew out of one arXiv paper has authors (29 of 29 books looked at).
- Where the publisher does not allow it, title, authors, source and pages are replaced by a
  sentence. The journal's short title, the volume, the year and the DOI are still there.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import httpx

from ..adapters.base import DAY, RateLimit
from ..http import HttpRequest, HttpResponse, Transport
from ..schema import Card, License, Provenance, Publication, PublishedVersion, Source, SourceType
from .outcome import SourceEndpoint

if TYPE_CHECKING:
    from ..cache import Cache

ENDPOINT = SourceEndpoint("zbmath", RateLimit(min_interval_s=1.0), timeout_s=25.0)
KEPT_S = 30 * DAY  # a paper rarely gets published from one week to the next

_WITHHELD = "zbMATH Open Web Interface contents unavailable"
_JOURNAL_FIRST = {"j": 0, "b": 1}  # then articles in books and proceedings


def build_request(source: Source) -> HttpRequest:
    return HttpRequest(
        "GET",
        "https://api.zbmath.org/v1/document/_search",
        params={"search_string": f"arxiv:{source.id}", "results_per_page": "20"},
    )


def _given(text: str | None) -> str | None:
    """The text, or None when there is none or the publisher does not allow it."""
    return None if not text or text.startswith(_WITHHELD) else text


def _links(document: dict[str, Any], kind: str) -> list[str]:
    return [link["identifier"] for link in document["links"] if link["type"] == kind]


def _citation(document: dict[str, Any]) -> str | None:
    source = document["source"] or {}
    if whole := _given(source.get("source")):
        return whole
    series = next(iter(source.get("series") or []), {})
    journal = _given(series.get("short_title")) or _given(series.get("title"))
    if journal is None:
        return None
    year = f"({series['year']})" if series.get("year") else None
    return " ".join(part for part in (journal, _given(series.get("volume")), year) if part)


def _kind(document: dict[str, Any]) -> str | None:
    """'j' an article in a journal, 'a' one in a book or proceedings, 'b' a book, 'p' a preprint."""
    return (document["document_type"] or {}).get("code")


def _is_published_version(document: dict[str, Any]) -> bool:
    if document["database"] == "arXiv" or _kind(document) == "p":
        return False
    return _kind(document) != "b" or bool((document["contributors"] or {}).get("authors"))


def _version(document: dict[str, Any]) -> PublishedVersion:
    year = document.get("year") or ""
    return PublishedVersion(
        title=_given((document["title"] or {}).get("title")),
        citation=_citation(document),
        year=int(year) if re.fullmatch(r"\d{4}", year) else None,
        doi=next(iter(_links(document, "doi")), None),
        zbmath_id=document.get("identifier"),
        url=document["zbmath_url"],
    )


def read(response: HttpResponse, source: Source) -> Publication:
    """What the answer says of this paper. Raises when it is not in the expected format."""
    if response.status == 404 and "No results found" in response.body["status"]["internal_code"]:
        documents = []
    elif response.status == 200:
        documents = [
            document
            for document in response.body["result"]
            if source.id in (re.sub(r"v\d+$", "", number) for number in _links(document, "arxiv"))
        ]
    else:
        raise ValueError(f"HTTP {response.status}")
    published = [document for document in documents if _is_published_version(document)]
    published.sort(key=lambda document: _JOURNAL_FIRST.get(_kind(document) or "", 2))
    # A volume's codes are the volume's, so they say nothing of the paper.
    own = published or [document for document in documents if document["database"] == "arXiv"]
    return Publication(
        versions=[_version(document) for document in published],
        msc=next((codes for document in own if (codes := [m["code"] for m in document["msc"]])), []),
        license=License(spdx="CC-BY-SA-4.0", attribution="zbMATH Open (https://zbmath.org), CC BY-SA 4.0"),
    )


def _with(card: Card, response: HttpResponse) -> Card:
    provenance = [p for p in card.provenance if p.field != "publication"]
    provenance.append(Provenance(field="publication", upstream=ENDPOINT.name, fetched_at=response.fetched_at))
    return card.model_copy(update={"publication": read(response, card.source), "provenance": provenance})


def with_kept(card: Card, cache: Cache) -> Card:
    """The card with what an earlier look-up found for its paper, if there was one. Asks nobody."""
    if card.source.type != SourceType.arxiv:
        return card
    kept = cache.get_response(ENDPOINT.name, build_request(card.source), KEPT_S)
    try:
        return card if kept is None or not kept.fresh else _with(card, kept.response)
    except Exception:  # kept from before this code read it differently
        return card


async def look_up(card: Card, transport: Transport, cache: Cache | None = None) -> tuple[Card, str | None]:
    """The card of an arXiv paper with its `publication`; or as it was, and why it is not known."""
    if cache is not None and (found := with_kept(card, cache)) is not card:
        return found, None
    request = build_request(card.source)
    try:
        response = await transport.send(ENDPOINT, request)
    except httpx.TimeoutException:
        return card, f"zbMATH Open did not answer within {ENDPOINT.timeout_s:g} s"
    except httpx.HTTPError as exc:
        return card, f"zbMATH Open unreachable ({type(exc).__name__})"
    if response.status not in (200, 404):
        return card, f"zbMATH Open answered HTTP {response.status}"
    try:
        found = _with(card, response)
    except Exception as exc:  # it changed its format
        return card, f"zbMATH Open's answer is not in the expected format ({type(exc).__name__})"
    if cache is not None:
        cache.put_response(ENDPOINT.name, request, response)
    return found, None


_READ = {
    "contributors": ("authors",), "database": (), "document_type": ("code",), "identifier": (), "links": (),
    "msc": (), "source": ("series", "source"), "title": ("title",), "year": (), "zbmath_url": (),
}


def trim(body: Any) -> Any:
    """The answer with only what `read` looks at, for a test fixture: no reviews, no references."""
    if not isinstance(body, dict) or not body.get("result"):
        return body
    documents = [
        {
            key: {part: document[key].get(part) for part in parts} if parts and document[key] else document[key]
            for key, parts in _READ.items()
        }
        for document in body["result"]
    ]
    return {"result": documents, "status": body["status"]}
