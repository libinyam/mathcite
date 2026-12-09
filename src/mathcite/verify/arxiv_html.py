"""Source check for arXiv cards: find the statement and its number in arXiv's HTML.

arXiv converts papers to HTML with LaTeXML (https://arxiv.org/html/<id><version>).
There each theorem-like environment is a `div.ltx_theorem` whose title carries
the number as typeset ("Theorem 1.1"), and each formula keeps its TeX in
`alttext`. So one page gives both things to check: the number, and the
statement under it.

Only /html is read: arXiv's robots.txt disallows /e-print and /src (the LaTeX
sources) for automated access, allows /html, and asks for 15 s between requests.
The page is the paper's full text, so it is never stored, only what the check
found.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

from ..adapters.base import RateLimit
from ..http import HttpRequest
from ..schema import Source
from .compare import Comparable, words


@dataclass(frozen=True)
class Endpoint:
    """What the transport needs to call arXiv: name (also the fixture key), pace, timeout."""

    name: str = "arxiv-html"
    timeout_s: float = 30.0
    rate_limit: RateLimit = RateLimit(min_interval_s=15.0)  # robots.txt: Crawl-delay: 15
    auth: None = None


ENDPOINT = Endpoint()


def html_url(source: Source) -> str:
    return f"https://arxiv.org/html/{source.id}{source.version or ''}"


def build_request(source: Source) -> HttpRequest:
    return HttpRequest("GET", html_url(source))


@dataclass(frozen=True)
class Block:
    """One theorem-like environment in the HTML."""

    anchor: str | None  # the div's id, for a link straight to it
    tag: str  # the number as typeset, e.g. "Theorem 1.1"; "" when unnumbered
    content: Comparable


def same_label(a: str, b: str) -> bool:
    """'Theorem 1.1' = 'theorem  1.1.'"""
    def norm(s: str) -> str:
        return " ".join(s.lower().replace(" ", " ").split()).rstrip(".")
    return norm(a) == norm(b)


_VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())
# Parts of a theorem's HTML that the card's LaTeX has in another form or not at all:
# citations, footnotes, numbers of equations and list items, cross-references, and
# undefined macros the converter could not expand.
_SKIP_CLASSES = frozenset({"ltx_cite", "ltx_note", "ltx_tag", "ltx_ref", "ltx_ERROR"})


def _classes(attrs: list[tuple[str, str | None]]) -> set[str]:
    return set((dict(attrs).get("class") or "").split())


class _TheoremParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self._stack: list[str] = []  # open elements inside the current theorem
        self._skip_depth: int | None = None  # depth of the subtree being skipped
        self._title_depth: int | None = None
        self._tag_depth: int | None = None
        self._in_theorem = False
        self._anchor: str | None = None
        self._tag: list[str] = []
        self._text: list[str] = []
        self._formulas: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = _classes(attrs)
        if not self._in_theorem:
            if tag == "div" and "ltx_theorem" in classes:
                self._in_theorem = True
                self._stack = ["div"]
                self._anchor = dict(attrs).get("id")
                self._tag, self._text, self._formulas = [], [], []
            return
        if tag in _VOID:
            if tag == "br" and self._skip_depth is None:
                self._text.append(" ")
            return
        self._stack.append(tag)
        depth = len(self._stack)
        if self._skip_depth is not None:
            return
        if self._title_depth is None and "ltx_title" in classes:
            self._title_depth = depth
            return
        if self._title_depth is not None:
            if "ltx_tag" in classes and self._tag_depth is None:
                self._tag_depth = depth
            return
        if tag == "math":
            self._formulas.append(dict(attrs).get("alttext") or "")
            self._text.append(" ")
            self._skip_depth = depth
        elif tag == "cite" or classes & _SKIP_CLASSES:
            self._text.append(" ")
            self._skip_depth = depth

    def handle_endtag(self, tag: str) -> None:
        if not self._in_theorem or tag in _VOID:
            return
        # Close up to the matching element; tolerate unclosed children.
        while self._stack:
            depth = len(self._stack)
            open_tag = self._stack.pop()
            if self._skip_depth == depth:
                self._skip_depth = None
            if self._tag_depth == depth:
                self._tag_depth = None
            if self._title_depth == depth:
                self._title_depth = None
            if open_tag == tag:
                break
        if not self._stack:
            self._finish()

    def handle_data(self, data: str) -> None:
        if not self._in_theorem or self._skip_depth is not None:
            return
        if self._title_depth is not None:
            if self._tag_depth is not None:
                self._tag.append(data)
            return
        self._text.append(data)

    def _finish(self) -> None:
        self._in_theorem = False
        tag = " ".join("".join(self._tag).split())
        content = Comparable(tuple(words("".join(self._text))), tuple(self._formulas))
        self.blocks.append(Block(self._anchor, tag, content))


def theorem_blocks(html: str) -> list[Block]:
    parser = _TheoremParser()
    parser.feed(html)
    parser.close()
    return parser.blocks


# --- trimming a recorded page for a fixture -------------------------------------

_THEOREM_DIV = re.compile(r'<div\b[^>]*\bclass="(?:[^"]*\s)?ltx_theorem(?:\s[^"]*)?"[^>]*>')
_DIV = re.compile(r"<div\b|</div\s*>")
_TITLE = re.compile(r"<title>.*?</title>", re.DOTALL)


def trim(html: str) -> str:
    """The page cut down to its title and theorem blocks: all the check reads.

    Fixtures keep only this, so the repository does not carry papers' full text.
    """
    parts = []
    pos = 0
    while match := _THEOREM_DIV.search(html, pos):
        depth, end = 0, len(html)
        for tag in _DIV.finditer(html, match.start()):
            depth += -1 if tag.group().startswith("</") else 1
            if depth == 0:
                end = tag.end()
                break
        parts.append(html[match.start() : end])
        pos = end
    title = _TITLE.search(html)
    head = title.group() if title else ""
    return f"<html><head>{head}</head><body>\n" + "\n".join(parts) + "\n</body></html>\n"


__all__ = [
    "ENDPOINT",
    "Block",
    "build_request",
    "html_url",
    "same_label",
    "theorem_blocks",
    "trim",
]
