"""What one source check found, before it is written on the card."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from typing import TYPE_CHECKING

from ..schema import Status

if TYPE_CHECKING:
    from ..adapters.base import RateLimit

VOID_TAGS = frozenset(
    ["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"]
)


@dataclass(frozen=True)
class SourceEndpoint:
    """What the transport needs to call a source page: name (also the fixture key), pace, timeout."""

    name: str
    rate_limit: RateLimit
    timeout_s: float = 30.0
    auth: None = None


class HTMLOffsetParser(HTMLParser):
    """HTMLParser that knows the character offsets in the input string of the current tag."""

    def __init__(self, raw: str) -> None:
        super().__init__(convert_charrefs=True)
        self._raw = raw
        starts = [0]
        for line in raw.splitlines(keepends=True):
            starts.append(starts[-1] + len(line))
        self._line_starts = starts

    def _tag_start(self) -> int:
        lineno, col = self.getpos()
        return self._line_starts[lineno - 1] + col

    def _tag_end(self) -> int:
        gt = self._raw.find(">", self._tag_start())
        return gt + 1 if gt >= 0 else len(self._raw)


@dataclass(frozen=True)
class Outcome:
    status: Status
    evidence: str
    url: str | None = None
    method: str | None = None  # None: nothing was checked (e.g. a kind of source with no check yet)
    lasting: bool = True  # a fact about the source as read; False when it could not be read now
