"""Query -> upstreams in parallel -> records -> merged cards."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import TYPE_CHECKING

from ..adapters import FORMAL_UPSTREAMS, Adapter, Query, run_adapter
from ..http import Transport
from ..schema import Formal, FormalMatch, SearchResult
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
) -> tuple[list[Formal], SearchResult]:
    """Lean candidates for a statement. Retrieved by similarity, so every match is 'candidate'.

    The search result they come from has a card for each, which verify_source can check.
    Five by default, more than DEFAULT_LIMIT: only one upstream answers, so a name it ranks
    4th (Matrix.rank_transpose in the benchmark) would be lost, and its results are short.
    """
    result = await search(FORMAL_UPSTREAMS, Query(text=statement, limit=limit), transport, cache)
    candidates = []
    for rank, card in enumerate(result.cards, 1):
        package, _, name = card.source.id.partition("/")
        candidates.append(
            Formal(
                name=name,
                package=package,
                type_signature=card.statement_latex,
                url=card.source.url,
                match=FormalMatch.candidate,
                match_evidence=f"{card.provenance[0].upstream} retrieval, rank {rank}; not judged",
            )
        )
    return candidates, result
