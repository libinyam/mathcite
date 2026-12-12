"""Query -> upstreams in parallel -> records -> merged cards."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import TYPE_CHECKING

from ..adapters import FORMAL_UPSTREAMS, Adapter, Query, run_adapter
from ..http import Transport
from ..schema import Formal, FormalMatch, SearchResult, UpstreamStatus
from ..verify import still_holds, with_source_check
from .merge import build_cards

if TYPE_CHECKING:
    from ..cache import Cache


async def search(
    adapters: Sequence[Adapter], query: Query, transport: Transport, cache: Cache | None = None
) -> SearchResult:
    """Ask every adapter at once. An upstream that fails is reported, never fatal.

    With a cache, cards whose source was checked before carry that result, while it still holds.
    """
    results = await asyncio.gather(*(run_adapter(a, query, transport, cache) for a in adapters))
    records = [record for result in results for record in result.records]
    cards = build_cards(records)
    if cache is not None:
        checks = {k: v for k, v in cache.get_checks(cards).items() if still_holds(v[1])}
        cards = [with_source_check(c, *checks[c.card_id]) if c.card_id in checks else c for c in cards]
        if cards:
            cache.put_cards(cards)
    return SearchResult(
        query=query.text,
        cards=cards,
        upstreams=[result.status for result in results],
    )


async def find_formal(
    statement: str, transport: Transport, limit: int = 5, cache: Cache | None = None
) -> tuple[list[Formal], list[UpstreamStatus]]:
    """Lean candidates for a statement. Retrieved by similarity, so every match is 'candidate'."""
    query = Query(text=statement, limit=limit)
    results = await asyncio.gather(*(run_adapter(a, query, transport, cache) for a in FORMAL_UPSTREAMS))
    candidates = [
        Formal(
            name=record.upstream_id or record.source.id,
            package=record.source.id.split("/", 1)[0],
            type_signature=record.statement_latex,
            url=record.source.url,
            match=FormalMatch.candidate,
            match_evidence=f"{record.upstream} retrieval, rank {rank}; not judged",
        )
        for result in results
        for rank, record in enumerate(result.records, 1)
    ]
    return candidates, [result.status for result in results]
