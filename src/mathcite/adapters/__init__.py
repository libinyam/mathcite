"""Registry of upstream adapters. Add a new one here after its tests pass."""

from __future__ import annotations

from .ai_results.adapter import ADAPTER as AI_RESULTS
from .base import Adapter, AdapterResult, Query, resting, run_adapter
from .hexagon.adapter import ADAPTER as HEXAGON
from .leansearch.adapter import ADAPTER as LEANSEARCH
from .loogle.adapter import ADAPTER as LOOGLE
from .stackexchange.adapter import MATH_SE, MATHOVERFLOW
from .theoremgraph.adapter import ADAPTER as THEOREMGRAPH
from .theoremsearch.adapter import ADAPTER as THEOREMSEARCH

ADAPTERS: dict[str, Adapter] = {
    a.name: a
    for a in (
        THEOREMSEARCH, LEANSEARCH, THEOREMGRAPH, LOOGLE, MATHOVERFLOW, MATH_SE, AI_RESULTS, HEXAGON
    )
}

# Which upstreams each MCP tool asks.
THEOREM_UPSTREAMS = (THEOREMSEARCH, LEANSEARCH)
FORMAL_UPSTREAMS = (LEANSEARCH, THEOREMGRAPH)
LEAN_UPSTREAMS = (LOOGLE,)
FORUM_UPSTREAMS = {"mathoverflow": MATHOVERFLOW, "math.stackexchange": MATH_SE}
# New results produced by AI systems, kept apart from established ones.
AI_RESULT_UPSTREAMS = (AI_RESULTS, HEXAGON)
UPSTREAMS_BY_TOOL: dict[str, tuple[Adapter, ...]] = {
    "search_theorems": THEOREM_UPSTREAMS,
    "find_formal": FORMAL_UPSTREAMS,
    "search_lean": LEAN_UPSTREAMS,
    "search_forums": tuple(FORUM_UPSTREAMS.values()),
    "search_ai_results": AI_RESULT_UPSTREAMS,
}

__all__ = [
    "ADAPTERS",
    "AI_RESULT_UPSTREAMS",
    "FORMAL_UPSTREAMS",
    "FORUM_UPSTREAMS",
    "LEAN_UPSTREAMS",
    "THEOREM_UPSTREAMS",
    "UPSTREAMS_BY_TOOL",
    "Adapter",
    "AdapterResult",
    "Query",
    "resting",
    "run_adapter",
]
