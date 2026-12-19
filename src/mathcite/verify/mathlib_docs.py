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

The card's `source.title` is the module, which says what page to open. When the card's upstream
does not give it (TheoremGraph), the docs' own index of every declaration does: one file, 6 MB
compressed and 70 MB when read, so what is needed of it is kept in the cache for a day.

A name that Mathlib has renamed stays for some months as a deprecated alias, so it is found with
the same type; upstreams keep returning such names for as long (#67). The docs print the attribute
above the header: `@[deprecated Foo.new (since := "2026-10-31")]`, or a message in quotes instead of
the name. The new name is on the same page nearly always (398 of 407, in 73 modules read on
2026-12-19), so its type is compared there and no other page is opened.

A structure's fields are listed under the structure, not as declarations of their own;
the check finds them there but does not compare their types yet.

robots.txt allows these pages (checked 2026-12-10). A page can run to a few hundred
KB; fixtures keep only the card's declaration.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

import httpx

from ..adapters.base import DAY, RateLimit
from ..adapters.leansearch.adapter import cut_off
from ..http import HttpRequest, HttpResponse, Transport
from ..schema import Card, Deprecation, Source, Status
from .lean_types import Telescope, Token, binder_group, compare, show, signature, telescope, tokens
from .outcome import VOID_TAGS, HTMLOffsetParser, Outcome, SourceEndpoint

if TYPE_CHECKING:
    from ..cache import Cache

METHOD = "mathlib-docs"
DOCS = "https://leanprover-community.github.io/mathlib4_docs/"
ENDPOINT = SourceEndpoint("mathlib-docs", RateLimit(min_interval_s=1.0))  # static pages on GitHub Pages
INDEX = SourceEndpoint("mathlib-docs-index", RateLimit(min_interval_s=1.0), timeout_s=60.0)


def declaration_name(source: Source) -> str | None:
    """'mathlib4/ContractingWith.fixedPoint' -> 'ContractingWith.fixedPoint'."""
    return source.id.split("/", 1)[1] if "/" in source.id else None


def page_url(module: str) -> str:
    return DOCS + module.replace(".", "/") + ".html"


def build_request(module: str) -> HttpRequest:
    return HttpRequest("GET", page_url(module))


def index_request() -> HttpRequest:
    return HttpRequest("GET", DOCS + "declarations/declaration-data.bmp")  # JSON, whatever its name says


def names_by_module(index: Any) -> dict[str, list[str]]:
    """What the check needs of the docs' index. A declaration's `docLink` there reads
    './Mathlib/Order/Basic.html#Foo.bar'."""
    out: dict[str, list[str]] = {}
    for name, entry in index["declarations"].items():
        page = entry["docLink"].partition("#")[0].removeprefix("./").removesuffix(".html")
        out.setdefault(page.replace("/", "."), []).append(name)
    return out


def trim_index(index: dict[str, Any], name: str) -> dict[str, Any]:
    """The index with no entry but this one, for a test fixture."""
    return {"declarations": {k: v for k, v in index["declarations"].items() if k == name}}


async def find_module(name: str, transport: Transport, cache: Cache | None) -> str | None:
    """The module whose docs page has the declaration, or None when the docs do not have it.

    When the docs do not answer, an index kept from another day can still say where a name is,
    but not that there is no such name: that raises, as without one.
    """

    def module_in(modules: dict[str, list[str]]) -> str | None:
        return next((module for module, names in modules.items() if name in names), None)

    request = index_request()
    kept = cache.get_response(INDEX.name, request, DAY) if cache is not None else None
    if kept is not None and kept.fresh:
        return module_in(kept.response.body)
    try:
        response = await transport.send(INDEX, request)
        if response.status != 200:
            raise httpx.HTTPError(f"HTTP {response.status}")
        modules = names_by_module(response.body)
    except (httpx.HTTPError, LookupError, TypeError, AttributeError):
        old = module_in(kept.response.body) if kept is not None else None
        if old is None:
            raise
        return old
    if cache is not None:
        cache.put_response(INDEX.name, request, HttpResponse(200, modules, response.fetched_at))
    return module_in(modules)


@dataclass
class Declaration:
    name: str
    kind: str = ""  # as the docs print it: 'theorem', 'noncomputable def', 'instance', …
    groups: list[list[Token]] = field(default_factory=list)  # one per binder group before the colon
    type: list[Token] = field(default_factory=list)
    source_url: str | None = None  # the declaration's lines on GitHub, at the commit the docs were built from
    deprecated: Deprecation | None = None  # as the attribute says it, before the new name is looked at

    @property
    def shown(self) -> str:
        """All of it as the docs print it, e.g. 'theorem Foo.bar {n : ℕ} (h : 0 < n) : n ≠ 0'."""
        binders = [show(group, limit=None) for group in self.groups]
        return " ".join([self.kind, self.name, *binders, ":", show(self.type, limit=None)])


# @[simp, deprecated Foo.new "in words" (since := "2026-10-31")]: every part after the word is optional.
_DEPRECATED = re.compile(
    r"""(?:@\[|,)\s*deprecated\b
        (?:\s+(?P<replacement>(?:«[^»]*»|[^\s"(),\]«])+))?
        (?:\s+"(?P<message>(?:[^"\\]|\\.)*)")?
        (?:\s+\(since\s*:=\s*"(?P<since>[^"]*)"\))?""",
    re.VERBOSE,
)


def read_deprecation(attributes: str) -> Deprecation | None:
    """What a declaration's attributes, as the docs print them, say about its name."""
    match = _DEPRECATED.search(attributes)
    if match is None:
        return None
    message = " ".join((match["message"] or "").replace('\\"', '"').split())
    return Deprecation(since=match["since"] or None, replacement=match["replacement"], message=message or None)


_PARTS = {"decl_kind": "kind", "decl_args": "args", "decl_type": "type"}  # the parts of a header that are read


class _DeclarationParser(HTMLParser):
    """Reads one declaration: its attributes, then its header: kind, binder groups, type, source link."""

    def __init__(self, name: str) -> None:
        super().__init__(convert_charrefs=True)
        self.found: Declaration | None = None
        self._name = name
        self._depth = 0  # depth inside the declaration's div; 0 outside it
        self._header_depth: int | None = None
        self._header_seen = False
        self._part: str | None = None  # 'attributes', 'kind', 'args' or 'type'
        self._part_depth = 0
        self._text = ""
        self._links: list[tuple[int, int, str]] = []
        self._link: tuple[int, str] | None = None  # start in _text, full name

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in VOID_TAGS:
            return
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        if self._depth == 0:
            if self.found is None and tag == "div" and "decl" in classes and a.get("id") == self._name:
                self.found = Declaration(self._name)
                self._depth = 1
            return
        self._depth += 1
        found = self.found
        if found is None:
            return
        href = a.get("href") or ""
        if tag == "a" and found.source_url is None and href.startswith("https://github.com/"):
            found.source_url = href
        if tag == "div" and "decl_header" in classes:
            self._header_depth, self._header_seen = self._depth, True
        if tag == "div" and "attributes" in classes and not self._header_seen:
            self._part, self._part_depth = "attributes", self._depth
            self._text, self._links = "", []
            return
        if self._header_depth is None or self._part is not None:
            if tag == "a" and self._part is not None and "#" in href:
                self._link = (len(self._text), unquote(href.split("#", 1)[1]))
            return
        part = next((_PARTS[c] for c in classes if c in _PARTS), None)
        if part is not None:
            self._part, self._part_depth = part, self._depth
            self._text, self._links = "", []

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS or self._depth == 0:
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
        if found is None:
            return
        if self._part == "attributes":
            found.deprecated = read_deprecation(self._text)
        elif self._part == "kind":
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


class _LayoutParser(HTMLOffsetParser):
    """Locates one declaration div (or the one owning a structure field) and any matching field's text."""

    def __init__(self, raw: str, name: str) -> None:
        super().__init__(raw)
        self._name = name
        self.decl_span: tuple[int, int] | None = None
        self.field_owner: str | None = None
        self.field_text: str | None = None
        self._current_decl: str | None = None
        self._decl_start = 0
        self._div_depth = 0
        self._keep_decl = False
        self._in_field = False
        self._li_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in VOID_TAGS:
            return
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        if tag == "div":
            if self._div_depth > 0:
                self._div_depth += 1
            elif "decl" in classes:
                self._current_decl = a.get("id")
                self._decl_start = self._tag_start()
                self._div_depth = 1
                self._keep_decl = self._current_decl == self._name and self.decl_span is None
        if self._in_field and tag == "li":
            self._li_depth += 1
        elif (
            not self._in_field
            and self.field_text is None
            and tag == "li"
            and "structure_field" in classes
            and a.get("id") == self._name
        ):
            self._in_field = True
            self._li_depth = 1
            self._parts = []
            self.field_owner = self._current_decl
            if self._div_depth > 0 and self.decl_span is None:
                self._keep_decl = True

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        if self._in_field and (tag == "li" or (tag == "ul" and self._li_depth == 1)):
            self._li_depth -= 1
            if self._li_depth <= 0:
                self._in_field = False
                self.field_text = " ".join("".join(self._parts).split())
        if tag == "div" and self._div_depth > 0:
            self._div_depth -= 1
            if self._div_depth == 0:
                if self._in_field:
                    self._in_field = False
                    self.field_text = " ".join("".join(self._parts).split())
                if self._keep_decl and self.decl_span is None:
                    self.decl_span = (self._decl_start, self._tag_end())
                self._current_decl = None
                self._keep_decl = False

    def handle_data(self, data: str) -> None:
        if self._in_field:
            self._parts.append(data)

    def close(self) -> None:
        super().close()
        if self._in_field:
            self._in_field = False
            self.field_text = " ".join("".join(self._parts).split())
        if self._keep_decl and self.decl_span is None:
            self.decl_span = (self._decl_start, len(self._raw))
            self._keep_decl = False


def find_field(html: str, name: str) -> FieldOf | None:
    layout = _LayoutParser(html, name)
    layout.feed(html)
    layout.close()
    if layout.field_owner is None or layout.field_text is None:
        return None
    structure = find_declaration(html, layout.field_owner)
    return FieldOf(structure, layout.field_text) if structure is not None else None


def trim(html: str, name: str) -> str:
    """The page cut down to the one declaration the check reads (for a field, its structure; for a
    deprecated name, also the new one), for a fixture."""
    names = [name]
    declaration = find_declaration(html, name)
    if declaration is not None and declaration.deprecated and declaration.deprecated.replacement:
        names.append(declaration.deprecated.replacement)
    spans = set()
    for wanted in names:
        layout = _LayoutParser(html, wanted)
        layout.feed(html)
        layout.close()
        if layout.decl_span is not None:
            spans.add(layout.decl_span)
    if not spans:
        return "<html><body></body></html>\n"
    kept = "\n".join(html[start:end] for start, end in sorted(spans))
    return f"<html><body>\n{kept}\n</body></html>\n"


_GITHUB = re.compile(r"https://github\.com/[^/]+/([^/]+)/blob/([0-9a-f]{7,40})/")


def _built_from(source_url: str | None) -> str:
    match = _GITHUB.match(source_url or "")
    return f"{match.group(1)} at {match.group(2)[:7]}" if match else "commit not shown"


def _telescope(declaration: Declaration) -> Telescope | None:
    """The declaration's whole type, or None when its binders could not be read."""
    binders = []
    for group in declaration.groups:
        read = binder_group(group) if group and group[0].text in "({[⦃" else None
        if read is None:
            return None
        binders += read
    return telescope(declaration.type, binders)


def _deprecation(old: Declaration, html: str) -> Deprecation | None:
    """What Mathlib says about the name, and how the new one compares when it is on this page."""
    said = old.deprecated
    new = find_declaration(html, said.replacement) if said is not None and said.replacement else None
    if said is None or new is None:
        return said
    ours, theirs = _telescope(old), _telescope(new)
    same = compare(ours, theirs).difference is None if ours is not None and theirs is not None else None
    return said.model_copy(update={"same_type": same, "declaration": new.shown})


def judge(card: Card, name: str, module: str, html: str) -> Outcome:
    """Compare the card with the declaration `name` on the docs page of `module`, and say when
    Mathlib has deprecated that name."""
    declaration = find_declaration(html, name)
    outcome = _judge(card, name, module, html, declaration)
    return outcome if declaration is None else replace(outcome, deprecated=_deprecation(declaration, html))


def _judge(card: Card, name: str, module: str, html: str, declaration: Declaration | None) -> Outcome:
    url = page_url(module)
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
    if cut_off(card.statement_latex):
        # Comparing would report the missing end as a change in Mathlib.
        return Outcome(
            Status.unverified,
            f"not compared: LeanSearch cut the end off the card's type; quote {where} "
            f"instead: `{declaration.shown}`",
            link,
            METHOD,
        )
    theirs = _telescope(declaration)
    if theirs is None:
        return Outcome(
            Status.unverified,
            f"could not check: {name} is in {where}, but its binders could not be read; compare by eye",
            link,
            METHOD,
            lasting=False,
        )
    ours = signature(card.statement_latex, name) or telescope(tokens(card.statement_latex))
    result = compare(ours, theirs)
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
        f"differently: compare by eye, and quote the docs' version: `{declaration.shown}`",
        link,
        METHOD,
    )


async def check(card: Card, transport: Transport, cache: Cache | None = None) -> Outcome:
    name, module = declaration_name(card.source), card.source.title
    if not name:
        return Outcome(Status.unverified, "the card names no declaration to look up", lasting=False)
    url = DOCS

    def unreadable(why: str) -> Outcome:
        return Outcome(Status.unverified, f"could not check: {why}", url, METHOD, lasting=False)

    if not module:
        try:
            module = await find_module(name, transport, cache)
        except (httpx.HTTPError, LookupError, TypeError, AttributeError) as exc:
            return unreadable(
                f"the card does not say what module {name} is in, and the Mathlib docs' index could not "
                f"be read ({type(exc).__name__}); try again later"
            )
        if module is None:
            return Outcome(
                Status.unverified,
                f"not found: the Mathlib docs have no {name}; it may have been renamed or removed since "
                "the card's upstream indexed it",
                url,
                METHOD,
            )
    request = build_request(module)
    url = request.url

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
    return judge(card, name, module, response.body)


__all__ = ["ENDPOINT", "METHOD", "Declaration", "check", "find_declaration", "judge", "page_url", "trim"]
