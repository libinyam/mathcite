"""Records from every upstream -> cards.

MVP: merge on hard identifiers only (same source id + same numbering, versions
collapsed). Similarity-based merging comes later and must mark its merges
'possibly_same' rather than 'same'.
"""

from __future__ import annotations

from ..adapters.leansearch.adapter import cut_off
from ..ids import dedupe_key, make_card_id
from ..schema import AlsoIn, Card, Provenance, SourceRecord, SourceType

_COPIED_FIELDS = (
    "kind", "title", "statement_latex", "statement_text", "source", "license", "formal", "answers",
    "ai_origin",
)


def _provenance(record: SourceRecord, stated_by: SourceRecord) -> list[Provenance]:
    """Where each field of `record` is from: `stated_by` for the statement, itself for the others."""
    provenance = []
    for name in _COPIED_FIELDS:
        if getattr(record, name) not in (None, []):
            origin = stated_by if name == "statement_latex" else record
            provenance.append(Provenance(field=name, upstream=origin.upstream, fetched_at=origin.fetched_at))
    return provenance


def _with_whole_type(
    primary: SourceRecord, rest: list[SourceRecord]
) -> tuple[SourceRecord, SourceRecord]:
    """A Lean type that LeanSearch cut, replaced by another upstream's whole one if there is one;
    and the record the type is from."""
    if primary.source.type == SourceType.lean and cut_off(primary.statement_latex):
        for other in rest:
            if other.statement_latex.strip() and not cut_off(other.statement_latex):
                return primary.model_copy(update={"statement_latex": other.statement_latex}), other
    return primary, primary


def build_cards(records: list[SourceRecord]) -> list[Card]:
    """Group records by hard identity. The first record of a group (best-ranked) is the primary."""
    groups: dict[str, list[SourceRecord]] = {}
    for record in records:
        groups.setdefault(dedupe_key(record.source, record.statement_latex), []).append(record)

    cards = []
    for first, *rest in groups.values():
        primary, stated_by = _with_whole_type(first, rest)
        card_id = make_card_id(primary.source, primary.statement_latex)
        also_in = []
        for other in rest:
            other_id = make_card_id(other.source, other.statement_latex)
            if other_id != card_id and all(a.card_id != other_id for a in also_in):
                also_in.append(
                    AlsoIn(card_id=other_id, source=other.source, upstream=other.upstream, relation="same")
                )
        cards.append(
            Card(
                card_id=card_id,
                kind=primary.kind,
                title=primary.title,
                statement_latex=primary.statement_latex,
                statement_text=primary.statement_text,
                source=primary.source,
                license=primary.license,
                formal=primary.formal,
                also_in=also_in,
                provenance=_provenance(primary, stated_by),
                answers=primary.answers,
                ai_origin=primary.ai_origin,
            )
        )
    return cards
