"""Query -> upstreams in parallel -> records -> merged cards."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import TYPE_CHECKING

from ..adapters import FORMAL_UPSTREAMS, Adapter, Query, run_adapter
from ..http import Transport
from ..schema import Formal, FormalMatch, SearchResult, UpstreamStatus
from .merge import build_cards

if TYPE_CHECKING:
    from ..cache import Cache


async def search(
    adapters: Sequence[Adapter], query: Query, transport: Transport, cache: Cache | None = None
) -> SearchResult:
    """Ask every adapter at once. An upstream that fails is reported, never fatal."""
    results = await asyncio.gather(*(run_adapter(a, query, transport, cache) for a in adapters))
    records = [record for result in results for record in result.records]
    return SearchResult(
        query=query.text,
        cards=build_cards(records),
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
