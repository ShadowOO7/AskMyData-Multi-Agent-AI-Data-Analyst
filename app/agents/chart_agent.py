"""
Chart Agent

Only reached when validated=True and needs_chart=True (see routers.py).
Takes whatever rows the SQL or Python path produced and, if the shape fits
(>=2 rows, one category field and one numeric field), generates a bar chart
via the MCP chart_tool. Axes are picked by data type, never by column order.
"""

import re
from pathlib import Path

from app.state import GraphState
from app import mcp_client

_CHART_SERVER = str(Path(__file__).parent.parent / "mcp_servers" / "chart_tool_server.py")


def _pick_axes(row: dict) -> tuple[str, str] | None:
    numeric_keys, non_numeric_keys = [], []
    for k, v in row.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            numeric_keys.append(k)
        else:
            non_numeric_keys.append(k)
    if not numeric_keys or not non_numeric_keys:
        return None
    return non_numeric_keys[0], numeric_keys[0]


MAX_CHART_ROWS = 40                      # more bars than this is unreadable; the table is the better view
_DATE_LIKE = re.compile(r"^\d{4}-\d{2}(-\d{2})?([ T].*)?$")


def is_chartable(rows) -> bool:
    """A result is worth charting when it has 2 to 40 rows with one label column and one numeric column."""
    if not rows or not (2 <= len(rows) <= MAX_CHART_ROWS):
        return False
    return _pick_axes(rows[0]) is not None


def suggest_chart_kind(rows) -> str:
    """'line' when the labels are dates or months (a trend), otherwise 'bar' (a comparison)."""
    axes = _pick_axes(rows[0]) if rows else None
    if axes is None:
        return "bar"
    labels = [str(r.get(axes[0], "")) for r in rows]
    return "line" if labels and all(_DATE_LIKE.match(x) for x in labels) else "bar"


def make_chart(rows, title: str, dataset: str | None = None) -> dict:
    """Build a chart on demand (used by the UI when the user says yes). Returns {"path", "error"}."""
    if not is_chartable(rows):
        return {"path": None, "error": "This result does not have a label column and a number column to chart."}
    x_field, y_field = _pick_axes(rows[0])
    return mcp_client.call_mcp_tool(
        _CHART_SERVER, "generate_bar_chart",
        {"data": rows, "x_field": x_field, "y_field": y_field, "title": title, "kind": suggest_chart_kind(rows)},
        dataset=dataset,
    )


def chart_agent_node(state: GraphState) -> GraphState:
    trace = list(state.get("trace", []))
    rows = state.get("sql_result") or []

    if state.get("interactive"):
        import pandas as pd
        from app.analysis import chart_spec
        spec=chart_spec(pd.DataFrame(rows),state["raw_query"])
        return {"chart_spec":spec,"chart_error":None if spec else "No numeric fields."}
    if len(rows) < 2:
        error = f"Not enough rows to chart (need at least 2, got {len(rows)}) - the result is a single aggregate value, not a breakdown."
        trace.append({"agent": "chart_agent", "action": "generate_chart", "detail": error})
        return {**state, "chart_path": None, "chart_error": error, "trace": trace}

    axes = _pick_axes(rows[0])
    if axes is None:
        error = f"Couldn't find both a category and a numeric field to chart. Fields: {list(rows[0].keys())}"
        trace.append({"agent": "chart_agent", "action": "generate_chart", "detail": error})
        return {**state, "chart_path": None, "chart_error": error, "trace": trace}

    x_field, y_field = axes
    result = mcp_client.call_mcp_tool(
        _CHART_SERVER,
        "generate_bar_chart",
        {"data": rows, "x_field": x_field, "y_field": y_field, "title": state["raw_query"], "kind": suggest_chart_kind(rows)},
    )

    trace.append({
        "agent": "chart_agent",
        "action": "generate_chart",
        "detail": f"x={x_field} y={y_field} error={result.get('error')} path={result.get('path')}",
    })

    return {**state, "chart_path": result.get("path"), "chart_error": result.get("error"), "trace": trace}
