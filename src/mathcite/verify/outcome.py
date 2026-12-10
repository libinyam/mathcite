"""What one source check found, before it is written on the card."""

from __future__ import annotations

from dataclasses import dataclass

from ..schema import Status


@dataclass(frozen=True)
class Outcome:
    status: Status
    evidence: str
    url: str | None = None
    method: str | None = None  # None: nothing was checked (e.g. a kind of source with no check yet)
    lasting: bool = True  # a fact about the source as read; False when it could not be read now
