"""Registry of upstream adapters. Add a new one here after its tests pass."""

from __future__ import annotations

from .ai_results.adapter import ADAPTER as AI_RESULTS
from .base import Adapter, AdapterResult, Query, run_adapter
from .hexagon.adapter import ADAPTER as HEXAGON
from .leansearch.adapter import ADAPTER as LEANSEARCH
from .stackexchange.adapter import MATH_SE, MATHOVERFLOW
from .theoremsearch.adapter import ADAPTER as THEOREMSEARCH

ADAPTERS: dict[str, Adapter] = {
    a.name: a for a in (THEOREMSEARCH, LEANSEARCH, MATHOVERFLOW, MATH_SE, AI_RESULTS, HEXAGON)
}

# Which upstreams each MCP tool asks.
THEOREM_UPSTREAMS = (THEOREMSEARCH, LEANSEARCH)
FORMAL_UPSTREAMS = (LEANSEARCH,)
FORUM_UPSTREAMS = {"mathoverflow": MATHOVERFLOW, "math.stackexchange": MATH_SE}
# New results produced by AI systems, kept apart from established ones.
AI_RESULT_UPSTREAMS = (AI_RESULTS, HEXAGON)

__all__ = [
    "ADAPTERS",
    "AI_RESULT_UPSTREAMS",
    "FORMAL_UPSTREAMS",
    "FORUM_UPSTREAMS",
    "THEOREM_UPSTREAMS",
    "Adapter",
    "AdapterResult",
    "Query",
    "run_adapter",
]
