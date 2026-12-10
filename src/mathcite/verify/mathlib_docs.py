"""Source check for Lean cards: find the declaration in the Mathlib docs and compare its type.

The docs (https://leanprover-community.github.io/mathlib4_docs/) are what doc-gen4
builds from Mathlib's master branch, together with Lean core, Batteries and the other
dependencies; they are rebuilt often. One page per module. Each declaration is a
`div.decl` whose id is its full name; its header has the kind (`decl_kind`), the
binders as the source declares them (`decl_args`) and the type after the colon
(`decl_type`). Names there link to their declarations, with the full name as the
anchor, and a "source" link names the commit the page was built from.

So the check says what it compared against: that commit. The card's type usually
comes from an upstream's index of an older Mathlib (LeanSearch does not say which),
so a difference may be a change in Mathlib since then; lean_types.py says what is set
aside as printing only. That is why the check never says 'failed': a difference shows
that Mathlib and the card disagree now, not that the card was wrong when indexed. And
because the docs move on, a kept result holds for a week only (verify.HOLDS_FOR).

A structure's fields are listed under the structure, not as declarations of their own;
the check finds them there but does not compare their types yet.

robots.txt allows these pages (checked 2026-12-10). A page can run to a few hundred
KB; fixtures keep only the card's declaration.
"""

from __future__ import annotations

import html as html_text
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import unquote

import httpx

from ..adapters.base import RateLimit
from ..http import HttpRequest, Transport
from ..schema import Card, Source, Status
from .lean_types import Token, binder_group, compare, telescope, tokens
from .outcome import Outcome

METHOD = "mathlib-docs"
DOCS = "https://leanprover-community.github.io/mathlib4_docs/"


@dataclass(frozen=True)
class Endpoint:
    """What the transport needs to call the docs: name (also the fixture key), pace, timeout."""

    name: str = "mathlib-docs"
    timeout_s: float = 30.0
    rate_limit: RateLimit = RateLimit(min_interval_s=1.0)  # static pages on GitHub Pages; no stated limit
    auth: None = None


ENDPOINT = Endpoint()


def declaration_name(source: Source) -> str | None:
    """'mathlib4/ContractingWith.fixedPoint' -> 'ContractingWith.fixedPoint'."""
    return source.id.split("/", 1)[1] if "/" in source.id else None


def page_url(module: str) -> str:
    return DOCS + module.replace(".", "/") + ".html"


def build_request(module: str) -> HttpRequest:
    return HttpRequest("GET", page_url(module))


@dataclass
class Declaration:
    name: str
    kind: str = ""  # as the docs print it: 'theorem', 'noncomputable def', 'instance', …
    groups: list[list[Token]] = field(default_factory=list)  # one per binder group before the colon
    type: list[Token] = field(default_factory=list)
    source_url: str | None = None  # the declaration's lines on GitHub, at the commit the docs were built from


_VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())
_PARTS = {"decl_kind": "kind", "decl_args": "args", "decl_type": "type"}  # the parts of a header that are read


class _DeclarationParser(HTMLParser):
    """Reads the header of one declaration: kind, binder groups, type, source link."""

    def __init__(self, name: str) -> None:
        super().__init__(convert_charrefs=True)
        self.found: Declaration | None = None
        self._name = name
        self._depth = 0  # depth inside the declaration's div; 0 outside it
        self._header_depth: int | None = None
        self._part: str | None = None  # 'kind', 'args' or 'type'
        self._part_depth = 0
        self._text = ""
        self._links: list[tuple[int, int, str]] = []
        self._link: tuple[int, str] | None = None  # start in _text, full name

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID:
            return
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        if self._depth == 0:
            if self.found is None and tag == "div" and "decl" in classes and a.get("id") == self._name:
                self.found = Declaration(self._name)
                self._depth = 1
            return
        self._depth += 1
        href = a.get("href") or ""
        if tag == "a" and self.found.source_url is None and href.startswith("https://github.com/"):
            self.found.source_url = href
        if tag == "div" and "decl_header" in classes:
            self._header_depth = self._depth
        if self._header_depth is None or self._part is not None:
            if tag == "a" and self._part is not None and "#" in href:
                self._link = (len(self._text), unquote(href.split("#", 1)[1]))
            return
        part = next((_PARTS[c] for c in classes if c in _PARTS), None)
        if part is not None:
            self._part, self._part_depth = part, self._depth
            self._text, self._links = "", []

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID or self._depth == 0:
            return
        if tag == "a" and self._link is not None:
            start, full = self._link
            linked = self._text[start:]
            begin = start + len(linked) - len(linked.lstrip())
            self._links.append((begin, start + len(linked.rstrip()), full))
            self._link = None
        if self._part is not None and self._depth == self._part_depth:
            self._end_part()
        if self._depth == self._header_depth:
            self._header_depth = None
        self._depth -= 1

    def handle_data(self, data: str) -> None:
        if self._part is not None:
            self._text += data

    def _end_part(self) -> None:
        found = self.found
        if self._part == "kind":
            found.kind = " ".join(self._text.split())
        elif self._part == "args" and self._text.strip() != ":":
            found.groups.append(tokens(self._text, self._links))
        elif self._part == "type":
            found.type = tokens(self._text, self._links)
        self._part = None


def find_declaration(html: str, name: str) -> Declaration | None:
    parser = _DeclarationParser(name)
    parser.feed(html)
    parser.close()
    return parser.found


@dataclass(frozen=True)
class FieldOf:
    """A structure or class field: the docs list it under its structure, not as a declaration."""

    structure: Declaration
    shown: str  # as the docs print it, e.g. 'principal (S : Ideal R) : Submodule.IsPrincipal S'


_DECL_START = re.compile(r'<div class="decl" id="([^"]+)">')
_TAG = re.compile(r"<[^>]+>")


def _field_start(html: str, name: str) -> int:
    return html.find(f'<li id="{html_text.escape(name, quote=False)}" class="structure_field">')


def _owner_start(html: str, field_start: int) -> re.Match[str] | None:
    """The declaration a field is listed under: the last one to start before it."""
    owners = list(_DECL_START.finditer(html, 0, field_start))
    return owners[-1] if owners else None


def find_field(html: str, name: str) -> FieldOf | None:
    start = _field_start(html, name)
    owner = _owner_start(html, start) if start >= 0 else None
    structure = find_declaration(html, html_text.unescape(owner.group(1))) if owner else None
    if structure is None:
        return None
    item = html[start : html.find("</li>", start)]
    return FieldOf(structure, " ".join(html_text.unescape(_TAG.sub("", item)).split()))


_DIV = re.compile(r"<div\b|</div>")


def trim(html: str, name: str) -> str:
    """The page cut down to the one declaration the check reads (for a field, its structure),
    for a fixture."""
    start = html.find(f'<div class="decl" id="{name}">')
    if start < 0 and (field_start := _field_start(html, name)) >= 0:
        owner = _owner_start(html, field_start)
        start = owner.start() if owner else -1
    if start < 0:
        return "<html><body></body></html>\n"
    depth, end = 0, len(html)
    for tag in _DIV.finditer(html, start):
        depth += -1 if tag.group().startswith("</") else 1
        if depth == 0:
            end = tag.end()
            break
    return f"<html><body>\n{html[start:end]}\n</body></html>\n"


_GITHUB = re.compile(r"https://github\.com/[^/]+/([^/]+)/blob/([0-9a-f]{7,40})/")


def _built_from(source_url: str | None) -> str:
    match = _GITHUB.match(source_url or "")
    return f"{match.group(1)} at {match.group(2)[:7]}" if match else "commit not shown"


def judge(card: Card, html: str, url: str) -> Outcome:
    """Compare the card with its declaration on the docs page at `url`."""
    name = declaration_name(card.source)
    module = card.source.title
    declaration = find_declaration(html, name)
    if declaration is None and (field_of := find_field(html, name)) is not None:
        owner = field_of.structure
        return Outcome(
            Status.unverified,
            f"not compared: {name} is a field of {owner.kind} {owner.name} in the Mathlib docs (built "
            f"from {_built_from(owner.source_url)}), shown as `{field_of.shown}`; the check does not "
            "compare the types of fields yet, so compare by eye",
            owner.source_url or f"{url}#{name}",
            METHOD,
            lasting=False,
        )
    if declaration is None:
        return Outcome(
            Status.unverified,
            f"not found: the Mathlib docs page of {module} has no {name}; it may have been renamed, "
            "moved or removed since the card's upstream indexed it",
            url,
            METHOD,
        )
    where = f"the Mathlib docs (built from {_built_from(declaration.source_url)})"
    link = declaration.source_url or f"{url}#{name}"
    docs_binders = []
    for group in declaration.groups:
        binders = binder_group(group) if group and group[0].text in "({[⦃" else None
        if binders is None:
            return Outcome(
                Status.unverified,
                f"could not check: {name} is in {where}, but its binders could not be read; compare by eye",
                link,
                METHOD,
                lasting=False,
            )
        docs_binders += binders
    result = compare(telescope(tokens(card.statement_latex)), telescope(declaration.type, docs_binders))
    if result.difference is None:
        evidence = (
            f"found as {declaration.kind} {name} in {where}: the same type, binder by binder, once "
            "names nothing depends on, and the names of instances and universes, are set aside"
        )
        if result.set_aside:
            evidence += "; also set aside: " + "; ".join(result.set_aside)
        return Outcome(Status.passed, evidence, link, METHOD)
    return Outcome(
        Status.unverified,
        f"type may differ: {name} in {where} reads differently; first difference at {result.difference}. "
        "Mathlib may have changed since the card's upstream indexed it, or the two only print it "
        "differently: compare by eye, and quote the docs' type",
        link,
        METHOD,
    )


async def check(card: Card, transport: Transport) -> Outcome:
    name, module = declaration_name(card.source), card.source.title
    if not name or not module:
        return Outcome(Status.unverified, "the card names no declaration and module to look up", lasting=False)
    request = build_request(module)
    url = request.url

    def unreadable(why: str) -> Outcome:
        return Outcome(Status.unverified, f"could not check: {why}", url, METHOD, lasting=False)

    try:
        response = await transport.send(ENDPOINT, request)
    except httpx.TimeoutException:
        return unreadable(f"the Mathlib docs did not answer within {ENDPOINT.timeout_s:g} s; try again later")
    except httpx.HTTPError as exc:
        return unreadable(f"the Mathlib docs are unreachable ({type(exc).__name__}); try again later")
    if response.status == 404:
        return Outcome(
            Status.unverified,
            f"not found: the Mathlib docs have no page for module {module}; it may have been renamed "
            "or removed since the card's upstream indexed it",
            url,
            METHOD,
            lasting=False,
        )
    if not 200 <= response.status < 300 or not isinstance(response.body, str):
        return unreadable(f"the Mathlib docs answered HTTP {response.status}; try again later")
    return judge(card, response.body, url)


__all__ = ["ENDPOINT", "METHOD", "Declaration", "check", "find_declaration", "judge", "page_url", "trim"]
