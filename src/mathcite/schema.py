"""The theorem card format, theorem-card/v0.1.

Defined once here and exported to schema/theorem-card-v0.1.json with
`mathcite export-schema`. CI fails when the two disagree, so a change here
ships with a re-export, and a breaking change with a new SCHEMA_VERSION.

Rule for every field: if no upstream gave it and no check produced it, leave it
empty. A card that looks complete but is missing a hypothesis is worse than a
card with a blank.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "theorem-card/v0.1"
SCHEMA_ID = (
    "https://raw.githubusercontent.com/libinyam/mathcite/main/"
    "schema/theorem-card-v0.1.json"
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Kind(StrEnum):
    theorem = "theorem"
    lemma = "lemma"
    proposition = "proposition"
    corollary = "corollary"
    definition = "definition"
    conjecture = "conjecture"
    discussion = "discussion"
    open_problem = "open_problem"
    other = "other"


class SourceType(StrEnum):
    arxiv = "arxiv"
    journal = "journal"
    textbook = "textbook"
    lean = "lean"
    wiki = "wiki"
    forum = "forum"
    notes = "notes"
    preprint = "preprint"  # a manuscript outside arXiv: an AI-result repository, Hexagon


class Status(StrEnum):
    passed = "passed"
    unverified = "unverified"
    failed = "failed"


class HypothesisOrigin(StrEnum):
    statement = "statement"
    convention = "convention"
    definition = "definition"


class FormalMatch(StrEnum):
    exact = "exact"
    generalization = "generalization"
    special_case = "special_case"
    related = "related"
    candidate = "candidate"


class Source(_Model):
    type: SourceType
    id: str = Field(
        description="Identifier within the source type, without version: "
        "'1703.00771', 'mathlib4/ContractingWith.fixedPoint_unique', "
        "'mathoverflow/89670'."
    )
    version: str | None = Field(None, description="Version of the source, e.g. 'v2' on arXiv.")
    label: str | None = Field(None, description="Numbering in the original, e.g. 'Theorem 3.2'.")
    title: str | None = Field(
        None,
        description="Title of the paper, book, Lean module or thread that contains the statement.",
    )
    page: str | None = None
    url: str | None = None
    doi: str | None = None
    authors: list[str] = Field(default_factory=list)
    year: int | None = None


class License(_Model):
    spdx: str | None = Field(
        None,
        description="SPDX identifier when known, e.g. 'CC-BY-SA-4.0'. "
        "Null when the upstream does not report it.",
    )
    attribution: str | None = Field(
        None, description="Attribution text that must accompany any reuse."
    )


class Hypothesis(_Model):
    text: str
    origin: HypothesisOrigin = Field(
        description="Where the hypothesis is stated: in the statement itself, in a "
        "global convention of the source, or inside a definition the statement uses."
    )


class Convention(_Model):
    text: str
    location: str | None = Field(
        None, description="Where the source states it, e.g. 'Section 1.2'."
    )


class Formal(_Model):
    name: str = Field(description="Full Lean name, e.g. 'ContractingWith.fixedPoint_unique'.")
    package: str = Field(description="Lean package, e.g. 'mathlib4'.")
    version: str | None = Field(
        None, description="Package version or commit, when the upstream reports it."
    )
    type_signature: str | None = None
    url: str | None = None
    match: FormalMatch = Field(
        description="How the declaration relates to the card's statement. "
        "'candidate': retrieved by similarity, not judged. 'exact' requires evidence."
    )
    match_evidence: str | None = None


class AlsoIn(_Model):
    card_id: str
    source: Source
    upstream: str
    relation: Literal["same", "possibly_same"] = Field(
        description="'same' when merged on a hard identifier, 'possibly_same' when only similar."
    )


class Provenance(_Model):
    field: str
    upstream: str = Field(
        description="Upstream service the field came from, or 'mathcite' "
        "when this project produced it."
    )
    fetched_at: datetime


class Deprecation(_Model):
    """A Lean name that Mathlib still has but asks not to use: it compiles with a warning, and is
    deleted some months later."""

    since: str | None = Field(None, description="The date Mathlib gives, e.g. '2026-10-31'.")
    replacement: str | None = Field(None, description="The name to use instead, when Mathlib gives one.")
    message: str | None = Field(None, description="What Mathlib says about it, when it says it in words.")
    same_type: bool | None = Field(
        None,
        description="Whether the replacement has the same type as this declaration in the docs; null "
        "when the two were not compared.",
    )
    declaration: str | None = Field(
        None, description="The replacement as the docs print it, with its type, when it was read."
    )


class SourceCheck(_Model):
    """What mathcite's check of the source found, so the result can be judged and redone."""

    method: str = Field(
        description="What was compared, e.g. 'arxiv-html': the statement and its number against "
        "arXiv's HTML of that version."
    )
    checked_at: datetime
    url: str | None = Field(
        None,
        description="Where it was looked for or found, e.g. "
        "'https://arxiv.org/html/1703.00771v2#S1.Thmtheorem1'.",
    )
    evidence: str = Field(description="What was found, including every difference noticed.")
    deprecated: Deprecation | None = Field(
        None,
        description="Set when the declaration was found, but Mathlib has deprecated its name. This is "
        "apart from the status: 'passed' still means that the card quotes the declaration as it is.",
    )


class Verification(_Model):
    source: Status = Field(
        Status.unverified,
        description="The statement and its numbering were found in the original.",
    )
    source_check: SourceCheck | None = Field(
        None, description="Set once the source was checked: how, when, and what was found."
    )
    hypotheses: Status = Field(
        Status.unverified,
        description="The hypotheses were extracted from the original and checked complete.",
    )
    formal: Status = Field(
        Status.unverified,
        description="The Lean correspondence was checked by type-checking, as an upstream "
        "reports it. mathcite does not build Lean itself.",
    )


class ClaimStatus(StrEnum):
    formal = "formal"
    paper = "paper"
    claim = "claim"


class AiOrigin(_Model):
    """Where an AI-produced result comes from and what its producer says backs it.

    `claim_status` is the producer's word, backed by the producer's own checks
    (its CI, its comparator configurations). mathcite does not build the Lean
    proofs; it records what the producer says at the pinned commit. It is not
    `verification.formal`, which stays about whether a Lean statement matches
    the paper's.
    """

    producer: str = Field(
        description="Who produced the result or its formalization, as the source states it, "
        "e.g. 'OpenAI', 'Anthropic (Claude)', 'Google (Gemini)', or the tools a Hexagon "
        "submitter declared."
    )
    contribution: Literal["result", "formalization"] = Field(
        description="'result': the AI produced the mathematics. 'formalization': the "
        "mathematics is a human paper and the AI produced its Lean proof."
    )
    claim_status: ClaimStatus = Field(
        description="What the producer offers as backing. 'formal': a Lean proof it says has no "
        "sorry (and passes its own checker); 'paper': a manuscript only; 'claim': an "
        "announcement with neither."
    )
    repo: str | None = Field(None, description="Git repository, e.g. 'github.com/openai/math'.")
    commit: str | None = Field(None, description="Commit the card was read at.")
    path: str | None = Field(None, description="Directory or file of the result in the repository.")
    toolchain: str | None = Field(
        None, description="Lean toolchain the producer pins, e.g. 'leanprover/lean4:v4.34.1'."
    )
    checker_configs: list[str] = Field(
        default_factory=list,
        description="Comparator configurations the producer declares for the result, "
        "relative to the repository root.",
    )
    formalization_urls: list[str] = Field(
        default_factory=list,
        description="Formal proofs the source links to elsewhere, e.g. a Palomar registry entry.",
    )
    paper: str | None = Field(
        None,
        description="The paper the result is from when it is not the source itself, "
        "e.g. 'arXiv:2608.13637' for a formalization of a human paper.",
    )
    human_understanding: str | None = Field(
        None,
        description="How much of the work a human submitter declares to understand "
        "(Hexagon: 'all', 'some' or 'none').",
    )


class Answer(_Model):
    """One answer to a forum question, quoted as posted.

    Each answer is its own post, with its own author and license (on Stack
    Exchange the CC BY-SA version follows the posting date), so it carries its
    own attribution instead of the question's.
    """

    id: str = Field(description="Site and answer id, e.g. 'mathoverflow/89716'.")
    url: str | None = None
    text: str = Field(
        description="The answer as posted, converted from HTML to plain text; math stays as "
        "$...$. Not summarized or rewritten."
    )
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    score: int | None = Field(None, description="Votes on the site when fetched.")
    accepted: bool = Field(False, description="The asker marked this answer as accepted.")
    license: License


class PublishedVersion(_Model):
    """One published version of a paper. What the index does not give, or may not, is null."""

    title: str | None = Field(None, description="Its title, which can differ from the preprint's.")
    citation: str | None = Field(
        None, description="Where it appeared, e.g. 'J. Geom. Anal. 19, No. 2, 452-479 (2009).'."
    )
    year: int | None = None
    doi: str | None = None
    zbmath_id: str | None = Field(None, description="zbMATH Open's number for it, e.g. '1200.54013'.")
    url: str | None = Field(None, description="Its page on zbMATH Open.")


class Publication(_Model):
    """Where an arXiv paper was published, as zbMATH Open lists it under the arXiv number.

    The card's `source` stays the arXiv version: the statement and its number are from there, and
    the published version can number its theorems differently.
    """

    versions: list[PublishedVersion] = Field(
        default_factory=list,
        description="Journal versions first. Empty: zbMATH Open lists none, which does not show "
        "that there is none.",
    )
    msc: list[str] = Field(
        default_factory=list,
        description="Codes of the Mathematics Subject Classification 2020, the main one first.",
    )
    license: License = Field(description="Of this block; the card's own `license` is the statement's.")


class Note(_Model):
    text: str
    url: str | None = None


class Card(_Model):
    """One mathematical statement as it appears in one source, with its counterparts elsewhere."""

    schema_version: Literal["theorem-card/v0.1"] = SCHEMA_VERSION
    card_id: str = Field(
        description="Stable id built from the main source, e.g. 'arxiv:2401.01234v2#thm-3.2'."
    )
    kind: Kind
    title: str | None = Field(None, description="Common name, e.g. 'Banach fixed-point theorem'.")
    statement_latex: str = Field(
        description="The statement as written in the source, in LaTeX. "
        "For source type 'lean' it is the Lean type, or the whole signature (name, parameters, "
        "type) when the upstream gives that, verbatim."
    )
    statement_text: str | None = Field(
        None,
        description="One-sentence natural-language version. Its provenance entry says who wrote it.",
    )
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    conclusion: str | None = None
    conventions: list[Convention] = Field(default_factory=list)
    dependencies: list[str] = Field(
        default_factory=list, description="Card ids or URLs of definitions the statement uses."
    )
    source: Source
    license: License
    formal: list[Formal] = Field(default_factory=list)
    formal_total: int | None = Field(
        None,
        description="Set when `formal` lists only some of the card's Lean declarations, as "
        "get_card does by default: how many there are in all. Null when `formal` is the full list.",
    )
    also_in: list[AlsoIn] = Field(default_factory=list)
    provenance: list[Provenance]
    verification: Verification = Field(default_factory=Verification)
    notes: list[Note] = Field(default_factory=list)
    answers: list[Answer] = Field(
        default_factory=list,
        description="Forum cards only: the accepted answer and the top-scored ones, each with "
        "its own author and license. Empty for every other card.",
    )
    publication: Publication | None = Field(
        None,
        description="arXiv cards only, once verify_source has looked it up: the paper's published "
        "versions. Null when nobody has looked, or the look-up failed.",
    )
    ai_origin: AiOrigin | None = Field(
        None,
        description="Set only on AI-produced results: producer, what backs the claim, and the "
        "pinned repository, commit and toolchain. Null for every other card.",
    )


def card_json_schema() -> dict[str, Any]:
    """The published JSON Schema for a card."""
    schema = Card.model_json_schema()
    schema["title"] = SCHEMA_VERSION
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        **schema,
    }


# --- Internal shapes: not part of the published card format. ---


class SourceRecord(_Model):
    """One upstream's view of one result, before merging. Adapters produce these."""

    upstream: str
    upstream_id: str | None = None
    kind: Kind
    title: str | None = None
    statement_latex: str
    statement_text: str | None = None
    source: Source
    license: License
    formal: list[Formal] = Field(default_factory=list)
    score: float | None = Field(
        None,
        description="The upstream's own relevance number, higher is better. "
        "Scales differ between upstreams; never compare across them.",
    )
    fetched_at: datetime
    answers: list[Answer] = Field(default_factory=list)
    ai_origin: AiOrigin | None = None


class UpstreamState(StrEnum):
    ok = "ok"
    timeout = "timeout"
    rate_limited = "rate_limited"
    error = "error"
    skipped = "skipped"  # not asked: it kept failing just now, and others were asked


class UpstreamStatus(_Model):
    upstream: str
    state: UpstreamState
    results: int = 0
    latency_ms: int | None = None
    detail: str | None = None
    quota_remaining: int | None = None
    cached_at: datetime | None = Field(
        None,
        description="Set when the results came from the local cache: when the upstream gave "
        "them. With state 'ok' the cached answer was still fresh; with any other state the "
        "upstream failed just now, or was skipped, and an older answer is shown instead.",
    )


class SearchResult(_Model):
    query: str
    cards: list[Card]
    upstreams: list[UpstreamStatus] = Field(
        description="Every upstream that was asked, including the ones that failed."
    )
