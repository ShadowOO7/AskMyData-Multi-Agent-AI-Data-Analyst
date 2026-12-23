"""Pure routing functions for the graph (kept separate so they can be tested without LangGraph)."""

from app.config import PipelineFlags
from app.state import GraphState


def route_after_planning(state: GraphState) -> str:
    return "python" if state.get("correlation_route") else "sql"


def route_after_validation(state: GraphState) -> str:
    flags = PipelineFlags.from_state(state)
    if not state.get("stop_retry") and flags.validator and flags.retry and not state.get("used_python"):
        fixable = (bool(state.get("sql_error")) or bool(state.get("missing_columns"))) and not state.get("not_computable")
        if not state.get("validated") and fixable and state.get("sql_retry_count", 0) < flags.max_retries:
            return "retry"
    if state.get("validated") and state.get("needs_chart"):
        return "chart"
    return "interpret"
