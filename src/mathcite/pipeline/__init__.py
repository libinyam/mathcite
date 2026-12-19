"""Query -> upstreams in parallel -> records -> merged cards."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import TYPE_CHECKING

from ..adapters import FORMAL_UPSTREAMS, Adapter, AdapterResult, Query, resting, run_adapter
from ..http import Transport
from ..ids import make_card_id
from ..schema import Formal, FormalMatch, SearchResult
from ..verify import still_holds, with_kept_publication, with_source_check
from .merge import build_cards

if TYPE_CHECKING:
    from ..cache import Cache

RRF_K = 60  # the usual constant: a first place is worth only a little more than a second


async def search(
    adapters: Sequence[Adapter], query: Query, transport: Transport, cache: Cache | None = None
) -> SearchResult:
    """Ask every adapter at once. An upstream that fails is reported, never fatal.

    With a cache, one that kept failing slowly just now is skipped, so that the others' results
    do not wait for it; never when it is the only one to ask.

    With a cache, cards whose source was checked before carry that result, while it still holds,
    and cards of a paper whose publication was looked up before carry that.
    """
    return _merged(query, await _ask(adapters, query, transport, cache), cache)


async def _ask(
    adapters: Sequence[Adapter], query: Query, transport: Transport, cache: Cache | None
) -> list[AdapterResult]:
    skips = {a.name: resting(a, cache) for a in adapters} if cache is not None else {}
    if all(skips.values()):  # nobody else to answer
        skips = {}
    return await asyncio.gather(*(run_adapter(a, query, transport, cache, skips.get(a.name)) for a in adapters))


def _merged(query: Query, results: list[AdapterResult], cache: Cache | None) -> SearchResult:
    records = [record for result in results for record in result.records]
    cards = build_cards(records)
    if cache is not None:
        checks = {k: v for k, v in cache.get_checks(cards).items() if still_holds(v[1])}
        cards = [with_source_check(c, *checks[c.card_id]) if c.card_id in checks else c for c in cards]
        cards = [with_kept_publication(c, cache) for c in cards]
        if cards:
            cache.put_cards(cards)
    return SearchResult(
        query=query.text,
        cards=cards,
        upstreams=[result.status for result in results],
    )


def _ranks(results: list[AdapterResult]) -> dict[str, dict[str, int]]:
    """Where each upstream ranked each Lean card: {card_id: {'leansearch': 2, 'theoremgraph': 1}}."""
    ranks: dict[str, dict[str, int]] = {}
    for result in results:
        for rank, record in enumerate(result.records, 1):
            card_id = make_card_id(record.source, record.statement_latex)
            ranks.setdefault(card_id, {}).setdefault(record.upstream, rank)  # listed twice: its best
    return ranks


async def find_formal(
    statement: str,
    transport: Transport,
    limit: int = 5,
    cache: Cache | None = None,
    adapters: Sequence[Adapter] = FORMAL_UPSTREAMS,
) -> tuple[list[Formal], SearchResult]:
    """Lean candidates for a statement. Retrieved by similarity, so every match is 'candidate'.

    Every adapter is asked for `limit`, and the best `limit` of them all are returned, by
    reciprocal rank fusion: a name counts 1 / (60 + rank) in each ranking it is in, added up.
    The upstreams' scores are on different scales, their ranks are not.

    The search result they come from has a card for each, which verify_source can check. Five by
    default, more than DEFAULT_LIMIT: with both upstreams answering 3 would do as well, but when
    one is down the other alone loses names it ranks 4th or 5th (docs/design.md, 默认条数).
    """
    query = Query(text=statement, limit=limit)
    results = await _ask(adapters, query, transport, cache)
    result = _merged(query, results, cache)
    ranks = _ranks(results)
    result.cards.sort(key=lambda card: -sum(1 / (RRF_K + rank) for rank in ranks[card.card_id].values()))
    candidates = []
    for card in result.cards[:limit]:
        package, _, name = card.source.id.partition("/")
        found = ", ".join(f"{upstream} rank {rank}" for upstream, rank in ranks[card.card_id].items())
        candidates.append(
            Formal(
                name=name,
                package=package,
                type_signature=card.statement_latex,
                url=card.source.url,
                match=FormalMatch.candidate,
                match_evidence=f"{found}; not judged",
            )
        )
    return candidates, result
