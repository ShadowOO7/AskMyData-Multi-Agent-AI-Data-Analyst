"""
Planner Agent - fully deterministic (no LLM call).

Routing used to depend on an LLM's "needs SQL / needs Python" guess, which was unreliable
(it missed correlation questions and once skipped SQL entirely), so it was replaced by
the regex router in app/routing.py. The planner now also costs zero tokens, which makes
the eval's latency and cost numbers describe the agents that actually do work.

It decides: SQL vs Python path, whether a chart was requested, and (if the memory flag is
on) retrieves business-term context for the dataset.
"""

from app import memory
from app.config import PipelineFlags
from app.datasets import default_dataset_name
from app.routing import decide_route
from app.state import GraphState


def planner_node(state: GraphState) -> GraphState:
    flags = PipelineFlags.from_state(state)
    dataset = state.get("dataset_name") or default_dataset_name()
    route = decide_route(state["raw_query"])

    plan = ["python_analysis" if route.correlation_route else "query_sql", "validate"]
    if route.needs_chart:
        plan.append("generate_chart")
    plan.append("interpret")

    trace = list(state.get("trace", []))
    detail = f"plan={plan}"
    if route.correlation_route:
        detail += " (routed to Python by keyword match: correlation)"
    if route.needs_chart:
        detail += " (chart requested by keyword match)"
    trace.append({"agent": "planner", "action": "decide_plan", "detail": detail})

    business_context = []
    if flags.memory:
        business_context = memory.retrieve_business_context(state["raw_query"], dataset=dataset)
        if business_context:
            trace.append({"agent": "planner", "action": "retrieve_memory", "detail": f"{len(business_context)} business-term note(s) retrieved"})

    return {
        **state,
        "dataset_name": dataset,
        "needs_sql": not route.correlation_route,
        "needs_python": route.correlation_route,
        "correlation_route": route.correlation_route,
        "needs_chart": route.needs_chart,
        "business_context": business_context,
        "plan": plan,
        "status": "querying",
        "trace": trace,
        "iteration_count": state.get("iteration_count", 0) + 1,
    }
