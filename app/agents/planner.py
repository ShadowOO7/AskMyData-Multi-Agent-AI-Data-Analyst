"""Deterministic routing with sample-only business memory."""

from app.state import GraphState
from app.memory import retrieve_business_context

_CORRELATION_KEYWORDS = ["correlat", "relationship between"]
_CHART_KEYWORDS = [
    "chart",
    "graph",
    "plot",
    "visuali",
    "histogram",
    "heatmap",
    "scatter",
]  # matches visualize/visualise


def planner_node(state: GraphState) -> GraphState:
    question_lower = state["raw_query"].lower()
    correlation_route = not state.get("snapshot") and any(
        kw in question_lower for kw in _CORRELATION_KEYWORDS
    )
    needs_chart = any(kw in question_lower for kw in _CHART_KEYWORDS)

    needs_python = correlation_route
    needs_sql = not correlation_route
    plan = []
    if needs_sql:
        plan.append("query_sql")
    if needs_python:
        plan.append("python_analysis")
    plan.append("validate")
    if needs_chart:
        plan.append("generate_chart")
    plan.append("interpret")

    trace = state.get("trace", [])
    detail = f"plan={plan}"
    if correlation_route:
        detail += " (routed to Python by keyword match: correlation)"
    if needs_chart:
        detail += " (chart requested by keyword match)"
    trace.append({"agent": "planner", "action": "decide_plan", "detail": detail})

    business_context = (
        [] if state.get("snapshot") else retrieve_business_context(state["raw_query"])
    )
    if business_context:
        trace.append(
            {
                "agent": "planner",
                "action": "retrieve_memory",
                "detail": f"{len(business_context)} business-term note(s) retrieved",
            }
        )

    return {
        **state,
        "needs_sql": needs_sql,
        "needs_python": needs_python,
        "correlation_route": correlation_route,
        "needs_chart": needs_chart,
        "business_context": business_context,
        "plan": plan,
        "status": "querying",
        "trace": trace,
        "iteration_count": state.get("iteration_count", 0) + 1,
    }
