"""Records from every upstream -> cards.

MVP: merge on hard identifiers only (same source id + same numbering, versions
collapsed). Similarity-based merging comes later and must mark its merges
'possibly_same' rather than 'same'.
"""

from __future__ import annotations

from ..ids import dedupe_key, make_card_id
from ..schema import AlsoIn, Card, Provenance, SourceRecord

_COPIED_FIELDS = (
    "kind", "title", "statement_latex", "statement_text", "source", "license", "formal", "answers",
    "ai_origin",
)


def _provenance(record: SourceRecord) -> list[Provenance]:
    return [
        Provenance(field=name, upstream=record.upstream, fetched_at=record.fetched_at)
        for name in _COPIED_FIELDS
        if getattr(record, name) not in (None, [])
    ]


def build_cards(records: list[SourceRecord]) -> list[Card]:
    """Group records by hard identity. The first record of a group (best-ranked) is the primary."""
    groups: dict[str, list[SourceRecord]] = {}
    for record in records:
        groups.setdefault(dedupe_key(record.source, record.statement_latex), []).append(record)

    cards = []
    for primary, *rest in groups.values():
        card_id = make_card_id(primary.source, primary.statement_latex)
        also_in = []
        provenance = _provenance(primary)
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
                provenance=provenance,
                answers=primary.answers,
                ai_origin=primary.ai_origin,
            )
        )
    return cards
