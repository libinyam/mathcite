"""MCP server: the main entry point for agents.

Tool descriptions are written for the agent that picks a tool: what it does,
what it does not, and which tool to use instead.

`build_server` makes a server around a given transport and cache, so tests can
run the real tools over MCP with replayed fixtures; `server` is the one that
`mathcite-mcp` runs, with the live transport and the default cache.
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .adapters import AI_RESULT_UPSTREAMS, FORUM_UPSTREAMS, THEOREM_UPSTREAMS, Query
from .cache import CARD_MAX_AGE, Cache
from .http import LiveTransport, Transport
from .pipeline import find_formal as _find_formal
from .pipeline import search
from .render import render_card, render_formal, render_search
from .schema import Card
from .verify import verify_source as _verify_source

INSTRUCTIONS = (
    "mathcite returns mathematical statements as cards: the statement, where it is "
    "stated (paper and theorem number, or Lean name), its license, and how much of it has "
    "been verified. A card is a lead to check, not a citation, until verified says otherwise: "
    "verify_source checks an arXiv card's statement and number against the paper. Hypotheses "
    "and Lean correspondences are not checked yet. Cards are short; get_card gives the full JSON. Answers may "
    "come from a local cache: the 'upstreams' line says when, and when an upstream failed and "
    "older cached results are shown instead."
)


def build_server(transport: Transport, cache: Cache | None) -> MCPServer:
    """The mathcite MCP server, asking upstreams through `transport`; `cache` None means no cache."""
    server = MCPServer(name="mathcite", instructions=INSTRUCTIONS)
    cards: dict[str, Card] = {}  # this session's cards; also kept in the cache when there is one

    def remember(found: list[Card]) -> None:
        for card in found:
            cards[card.card_id] = card
        if cache is not None:
            cache.put_cards(found)

    def lookup(card_id: str) -> Card:
        card = cards.get(card_id) or (cache.get_card(card_id) if cache is not None else None)
        if card is None:
            raise ToolError(
                f"unknown card_id {card_id!r}: not returned by a search here in the last "
                f"{CARD_MAX_AGE.days} days; run search_theorems, search_forums or search_ai_results first"
            )
        return card

    @server.tool(
        description=(
            "Find theorems by meaning. Searches theorem statements in arXiv papers (TheoremSearch) "
            "and Mathlib declarations (LeanSearch) in parallel and returns short cards: statement, "
            "source with theorem number, and verification status. Phrase the query as the statement "
            "you are looking for, in words or LaTeX. `limit` is per upstream (1-10). Paper cards are "
            "not linked to Lean names yet: call find_formal with a statement for Lean candidates. "
            "Before citing a paper card, call verify_source on it. For questions and discussions use "
            "search_forums."
        )
    )
    async def search_theorems(query: str, limit: int = 5) -> str:
        q = Query(text=query, limit=max(1, min(limit, 10)))
        result = await search(THEOREM_UPSTREAMS, q, transport, cache)
        remember(result.cards)
        return render_search(result)

    @server.tool(
        description=(
            "Full JSON of one card returned earlier by search_theorems, search_forums or "
            "search_ai_results, in this session or an earlier one: provenance of every field, "
            "license and attribution text, verification status, forum answers in full, and for "
            "AI-produced results the producer, pinned commit and what backs the claim. Cards are "
            f"kept in a local cache for {CARD_MAX_AGE.days} days; an older or unknown id needs a "
            "new search."
        )
    )
    def get_card(card_id: str) -> dict[str, Any]:
        return lookup(card_id).model_dump(mode="json")

    @server.tool(
        description=(
            "Check one card against its original source and record the result on the card. For an "
            "arXiv card: open arXiv's HTML of that exact version, find the card's theorem number, and "
            "compare the statement under it with the card's: words exactly, formulas after "
            "normalizing. 'passed': number and statement found. 'unverified': anything else; the "
            "evidence opens with the finding, then the details. 'number may be wrong': the statement "
            "is in the paper word for word but under another number; cite the statement, and check "
            "the PDF before citing a number. 'statement differs' / 'formulas may differ': quote the "
            "original, not the card. 'number not found' / 'could not check': treat the card as "
            "unchecked. It never says 'failed': arXiv's HTML can number differently from the PDF. "
            "It checks that the card "
            "quotes the paper faithfully, not that the theorem is true, and not hypotheses stated "
            "elsewhere in the paper (global conventions). arXiv asks for 15 s between requests, so a "
            "check can take that long. Other kinds of cards (Lean, forums, AI results) are not "
            "checked yet. Results are kept, so later searches show them."
        )
    )
    async def verify_source(card_id: str) -> str:
        card, outcome = await _verify_source(lookup(card_id), transport)
        remember([card])
        if outcome.lasting and cache is not None:
            cache.put_check(card)
        if outcome.method is None:
            return f"Not checked: {outcome.evidence}."
        return render_card(1, card)

    @server.tool(
        description=(
            "Candidate Mathlib declarations for a mathematical statement, via LeanSearch. Every "
            "candidate is marked match: candidate, meaning retrieved by similarity and not judged: "
            "it may be more general, a special case, or only related. Do not present one as the "
            "formal version of the statement without comparing the types."
        )
    )
    async def find_formal(statement: str, limit: int = 5) -> str:
        candidates, statuses = await _find_formal(statement, transport, max(1, min(limit, 10)), cache)
        return render_formal(candidates, statuses)

    @server.tool(
        description=(
            "Search questions on MathOverflow and Mathematics Stack Exchange through the official "
            "Stack Exchange API. Returns title, question text, link, author and the post's CC BY-SA "
            "license, and up to two answers per question (the accepted one, then the highest-scored), "
            "quoted as posted and clipped here; get_card has their full text. Each answer has its own "
            "author and license: keep that attribution when quoting it. Votes and acceptance are not "
            "proof. Good for research-level questions, counterexamples and 'where is this proved'. "
            "For theorem statements use search_theorems."
        )
    )
    async def search_forums(
        query: str,
        site: Literal["both", "mathoverflow", "math.stackexchange"] = "both",
        tags: list[str] | None = None,
        accepted_only: bool = False,
        limit: int = 5,
    ) -> str:
        adapters = list(FORUM_UPSTREAMS.values()) if site == "both" else [FORUM_UPSTREAMS[site]]
        q = Query(text=query, limit=max(1, min(limit, 10)), tags=tags or [], accepted_only=accepted_only)
        result = await search(adapters, q, transport, cache)
        remember(result.cards)
        return render_search(result)

    @server.tool(
        description=(
            "Search new results produced by AI systems: the repositories OpenAI, Anthropic and "
            "Google publish (openai/math, anthropics/formal-math, google/gemini-math, read at pinned "
            "commits) and the Hexagon preprint server for AI-assisted mathematics. Each card names the "
            "producer and what backs the claim: 'formal' (the producer publishes a Lean proof), "
            "'paper' (a manuscript only) or 'claim'. That label is the producer's own word: mathcite "
            "does not build the proofs itself. These results are recent and mostly unrefereed: present "
            "them as claims with their producer, never as established theorems. `formal_only` keeps "
            "Lean-backed results. Use short key phrases ('Hirsch conjecture', 'zeta zeros'). For "
            "established results use search_theorems."
        )
    )
    async def search_ai_results(query: str, limit: int = 5, formal_only: bool = False) -> str:
        q = Query(text=query, limit=max(1, min(limit, 10)), formal_only=formal_only)
        result = await search(AI_RESULT_UPSTREAMS, q, transport, cache)
        remember(result.cards)
        return render_search(result)

    return server


# Building it touches neither the network nor the disk: the cache opens its file on first use.
server = build_server(LiveTransport(), Cache.default())  # Cache.default() is None when MATHCITE_CACHE=off


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
