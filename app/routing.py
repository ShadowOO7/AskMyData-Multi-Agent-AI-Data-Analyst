"""
Deterministic routing: pure functions, no LLM, no I/O.

Early versions asked the LLM "does this need SQL or Python?" and its answer
flipped between runs (and once skipped SQL entirely). Routing is now a regex
check on the question text, so the same question always takes the same path.
The only remaining non-determinism in the pipeline is the LLM's SQL and its
narration, which is what the eval repeats and measures.
"""

import re
from dataclasses import dataclass

_CORRELATION_RE = re.compile(r"\bcorrelat\w*|\brelationship between\b", re.IGNORECASE)
_CHART_RE = re.compile(r"\b(?:chart\w*|graph\w*|plot\w*|visuali[sz]\w*)", re.IGNORECASE)


@dataclass(frozen=True)
class Route:
    correlation_route: bool   # True -> Python Agent (pandas) instead of SQL Agent
    needs_chart: bool         # True -> Chart Agent runs after a validated result


def decide_route(question: str) -> Route:
    q = question or ""
    return Route(
        correlation_route=bool(_CORRELATION_RE.search(q)),
        needs_chart=bool(_CHART_RE.search(q)),
    )
