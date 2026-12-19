"""Checking a card against its original source: `verification.source`.

Two checks so far:

- arXiv cards: arXiv's HTML of the card's version (arxiv_html.py), below.
- Lean cards: the declaration in the Mathlib docs, its type compared with the
  card's (mathlib_docs.py, lean_types.py). 'passed' means found with the same
  type in the docs as built from the commit the evidence names; anything else is
  'unverified', with the evidence opening 'type may differ:', 'not found:',
  'not compared:' (a structure field, or a type LeanSearch cut) or 'could not
  check:'. With 'type may differ:' and 'not compared:' the evidence gives the docs'
  version, to quote instead. It never says failed either; mathlib_docs.py says why.
  A name that Mathlib has deprecated is found like any other: that it is deprecated, and
  what to use instead, is `source_check.deprecated`, whatever the status.

What the arXiv check's results mean:

- passed: the card's number is there, and the statement under it has the same
  words and, after normalizing, the same formulas.
- unverified: everything else, with what was found: a word that differs, a
  formula that differs, or the statement under another number. The evidence
  opens with the finding ('number may be wrong:', 'statement differs:',
  'formulas may differ:', 'number not found:', 'could not check:'), then the
  details, so a reader who stops early still knows what is in doubt.

It never says failed. The HTML is arXiv's conversion of the LaTeX, and its
numbering can differ from the PDF's (custom section numbers, appendices): seen on
2026-12-09, a statement found word for word as "Corollary 2.8" where the card
says 3.7. Which one the PDF has cannot be told from here, so the difference is
reported, not judged.

The check reads the original only: no model, no guessing.

With an arXiv check, zbMATH Open is asked where the paper was published (zbmath.py). That is
not part of the check: it changes no status, and when it fails the check stands.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx

from ..http import Transport
from ..schema import Card, Provenance, SourceCheck, SourceType, Status
from . import arxiv_html, mathlib_docs, zbmath
from .arxiv_html import Block, same_label, theorem_blocks
from .compare import Comparable, formula_differences, from_latex, similarity, word_differences
from .outcome import Outcome
from .zbmath import with_kept as with_kept_publication

if TYPE_CHECKING:
    from ..cache import Cache

METHOD_ARXIV = "arxiv-html"
METHOD_MATHLIB = mathlib_docs.METHOD

# How long a kept check still holds. An arXiv version never changes, so its check holds as long
# as it is kept; the Mathlib docs follow Mathlib, so a check of them holds as long as a Mathlib
# search is reused (LeanSearch's cache_ttl_s).
HOLDS_FOR = {METHOD_MATHLIB: timedelta(days=7)}


def _words_in_common(a: Comparable, b: Comparable) -> str:
    return f"{similarity(a, b):.0%} of words in common"


_OWN_NAME = re.compile(r"\s+[(\[].*[)\]]\s*$")


def card_number(label: str | None) -> str | None:
    """The number in a card's label: 'Theorem A.4 (Spectral theorem)' -> 'Theorem A.4'.
    None when the label has no number at all ('Lemma')."""
    if not label:
        return None
    label = _OWN_NAME.sub("", label).strip()
    return label if len(label.split()) > 1 else None


def judge(card: Card, blocks: list[Block], url: str) -> Outcome:
    """Compare the card with the theorem blocks of the original."""
    label = card_number(card.source.label)
    where = f"arXiv HTML of {card.source.id}{card.source.version or ''}"
    ours = from_latex(card.statement_latex)

    def outcome(status: Status, evidence: str, block: Block | None = None, lasting: bool = True) -> Outcome:
        link = f"{url}#{block.anchor}" if block is not None and block.anchor else url
        return Outcome(status, evidence, link, METHOD_ARXIV, lasting)

    def exact(block: Block) -> bool:
        return block.content.words == ours.words and block.content.math == ours.math

    if not blocks:
        return outcome(
            Status.unverified,
            f"could not check: found no theorem environments in the {where}; the conversion may "
            "have lost them, so check the PDF by hand",
            lasting=False,
        )

    labelled = [b for b in blocks if label and same_label(b.tag, label)]
    best = None
    if labelled:
        best = max(
            labelled,
            key=lambda b: (exact(b), b.content.words == ours.words, similarity(b.content, ours)),
        )
        if exact(best):
            return outcome(
                Status.passed,
                f"found as {best.tag} in the {where}: same words and, after normalizing, same formulas",
                best,
            )
        if best.content.words == ours.words:
            diffs = "; ".join(formula_differences(best.content, ours))
            return outcome(
                Status.unverified,
                f"formulas may differ: {best.tag} in the {where} has the same words, but after "
                f"normalizing its formulas differ ({diffs}). The converter may have rewritten them, "
                "so compare by eye",
                best,
            )

    # The statement itself is in the paper; only its number is in doubt.
    elsewhere = next((b for b in blocks if b not in labelled and exact(b)), None)
    if elsewhere is not None:
        in_paper = f"the statement is in the {where} word for word"
        found_as = f"as {elsewhere.tag}" if elsewhere.tag else "as an unnumbered statement"
        check_pdf = "The HTML can number differently from the PDF, so check the PDF before citing"
        if not label:
            shown = f" ({card.source.label!r})" if card.source.label else ""
            evidence = f"no number on the card{shown}: {in_paper}, {found_as}"
            if elsewhere.tag:
                evidence += f". {check_pdf} that number"
        else:
            there = f"the HTML's {label} is a different statement" if labelled else f"the HTML has no {label}"
            evidence = f"number may be wrong: {in_paper}, but {found_as}; {there}. {check_pdf} the number"
        return outcome(Status.unverified, evidence, elsewhere)

    if best is not None:
        diffs = "; ".join(word_differences(best.content, ours))
        return outcome(
            Status.unverified,
            f"statement differs: {label} in the {where} reads differently "
            f"({_words_in_common(best.content, ours)}): {diffs}",
            best,
        )

    closest = max(blocks, key=lambda b: similarity(b.content, ours))
    if label:
        missing = f"number not found: the {where} has no {label}"
    else:
        shown = f" ({card.source.label!r})" if card.source.label else ""
        missing = f"no number on the card{shown}, and no exact match in the {where}"
    return outcome(
        Status.unverified,
        f"{missing}; the closest statement there is "
        f"{closest.tag or 'an unnumbered one'} ({_words_in_common(closest.content, ours)})",
        closest,
    )


def _why_not(card: Card) -> str | None:
    """Why there is nothing to check on this card, or None."""
    source = card.source
    if source.type == SourceType.lean:
        return None
    if source.type != SourceType.arxiv:
        return f"no source check for {source.type} cards yet; only arXiv papers and Lean declarations"
    if not source.version:
        return "the card names no arXiv version, and numbering can change between versions"
    if not source.label and not card.statement_latex.strip():
        return "the card has no theorem number or statement to look for"
    return None


async def check_source(card: Card, transport: Transport, cache: Cache | None = None) -> Outcome:
    if why_not := _why_not(card):
        return Outcome(Status.unverified, why_not, lasting=False)
    source = card.source
    if source.type == SourceType.lean:
        return await mathlib_docs.check(card, transport, cache)

    request = arxiv_html.build_request(source)
    url = request.url

    def unreadable(why: str) -> Outcome:
        return Outcome(Status.unverified, f"could not check: {why}", url, METHOD_ARXIV, lasting=False)

    try:
        response = await transport.send(arxiv_html.ENDPOINT, request)
    except httpx.TimeoutException:
        return unreadable(f"arXiv did not answer within {arxiv_html.ENDPOINT.timeout_s:g} s; try again later")
    except httpx.HTTPError as exc:
        return unreadable(f"arXiv unreachable ({type(exc).__name__}); try again later")
    if response.status == 404:
        return unreadable(f"arXiv has no HTML of {source.id}{source.version}; check the PDF by hand")
    if not 200 <= response.status < 300 or not isinstance(response.body, str):
        return unreadable(f"arXiv answered HTTP {response.status}; try again later")
    return judge(card, theorem_blocks(response.body), url)


def still_holds(check: SourceCheck, now: datetime | None = None) -> bool:
    """Whether a kept check is recent enough to show again (see HOLDS_FOR)."""
    holds_for = HOLDS_FOR.get(check.method)
    return holds_for is None or (now or datetime.now(UTC)) - check.checked_at < holds_for


def without_expired_check(card: Card, now: datetime | None = None) -> Card:
    """The card as it was before its source check, if that no longer holds; otherwise unchanged."""
    check = card.verification.source_check
    if check is None or still_holds(check, now):
        return card
    verification = card.verification.model_copy(update={"source": Status.unverified, "source_check": None})
    provenance = [p for p in card.provenance if p.field != "verification.source"]
    return card.model_copy(update={"verification": verification, "provenance": provenance})


def with_source_check(card: Card, status: Status, check: SourceCheck) -> Card:
    """The card with the result of a source check, and provenance saying mathcite made it."""
    verification = card.verification.model_copy(update={"source": status, "source_check": check})
    provenance = [p for p in card.provenance if p.field != "verification.source"]
    provenance.append(Provenance(field="verification.source", upstream="mathcite", fetched_at=check.checked_at))
    return card.model_copy(update={"verification": verification, "provenance": provenance})


async def verify_source(
    card: Card, transport: Transport, now: datetime | None = None, cache: Cache | None = None
) -> tuple[Card, Outcome]:
    """Check the card's source, and look up where an arXiv paper was published at the same time.
    The card comes back unchanged when there is nothing to check.

    `cache` keeps the docs' index of declarations (mathlib_docs.py) and zbMATH Open's answer
    (zbmath.py), never the result of the check.
    """
    if card.source.type == SourceType.arxiv and _why_not(card) is None:
        outcome, (card, note) = await asyncio.gather(
            check_source(card, transport, cache), zbmath.look_up(card, transport, cache)
        )
        outcome = replace(outcome, note=note)
    else:
        outcome = await check_source(card, transport, cache)
    if outcome.method is None:
        return card, outcome
    check = SourceCheck(
        method=outcome.method,
        checked_at=now or datetime.now(UTC),
        url=outcome.url,
        evidence=outcome.evidence,
        deprecated=outcome.deprecated,
    )
    return with_source_check(card, outcome.status, check), outcome


def for_fixture(card: Card, body: Any) -> tuple[str, Any]:
    """The answer of the card's source cut down to what the check reads, and the endpoint it came
    from: what a fixture keeps."""
    if card.source.type == SourceType.lean:
        name = mathlib_docs.declaration_name(card.source) or ""
        if isinstance(body, dict):  # the index had no such name, so no page was opened
            return mathlib_docs.INDEX.name, mathlib_docs.trim_index(body, name)
        return mathlib_docs.ENDPOINT.name, mathlib_docs.trim(body, name) if isinstance(body, str) else body
    return arxiv_html.ENDPOINT.name, arxiv_html.trim(body) if isinstance(body, str) else body


__all__ = [
    "METHOD_ARXIV",
    "METHOD_MATHLIB",
    "Outcome",
    "card_number",
    "check_source",
    "for_fixture",
    "judge",
    "still_holds",
    "verify_source",
    "with_kept_publication",
    "with_source_check",
    "without_expired_check",
]
