"""
Python Agent: correlation questions via the MCP pandas tool.

Candidate columns come from the dataset's schema (numeric types only) and column
mentions are matched with the dataset's aliases ("experience" -> years_experience),
so a new dataset works without editing this file. No retry loop: a failure means the
deterministic lookup could not find two numeric columns, and retrying cannot change that.
"""

from pathlib import Path

from app import mcp_client
from app.datasets import get_dataset, default_dataset_name
from app.state import GraphState
from app.utils import mentioned_columns

_PYTHON_SERVER = str(Path(__file__).parent.parent / "mcp_servers" / "python_tool_server.py")
_SQL_SERVER = str(Path(__file__).parent.parent / "mcp_servers" / "sql_tool_server.py")
_NUMERIC_TYPE_KEYWORDS = ["INT", "DOUBLE", "FLOAT", "DECIMAL", "NUMERIC", "REAL", "HUGEINT"]


def _numeric_columns(dataset: str) -> list[str]:
    try:
        schema = mcp_client.get_schema_cached(_SQL_SERVER, dataset)
        if not isinstance(schema, dict) or schema.get("error"):
            return []
        return [c["name"] for c in schema.get("columns", []) if any(k in c["type"].upper() for k in _NUMERIC_TYPE_KEYWORDS)]
    except Exception:
        return []


def python_agent_node(state: GraphState) -> GraphState:
    trace = list(state.get("trace", []))
    dataset = state.get("dataset_name") or default_dataset_name()
    candidates = _numeric_columns(dataset)
    cols = mentioned_columns(state["raw_query"], candidates, get_dataset(dataset).aliases)

    if len(cols) < 2:
        error = (f"Could not confidently identify two numeric columns to correlate from the question "
                 f"(found: {cols}). Known numeric columns: {candidates}.")
        trace.append({"agent": "python_agent", "action": "extract_columns", "detail": error})
        return {**state, "used_python": True, "sql_query": None, "sql_result": None, "sql_error": error,
                "trace": trace, "status": "validating"}

    col_x, col_y = cols[0], cols[1]
    result = mcp_client.call_mcp_tool(_PYTHON_SERVER, "compute_correlation", {"column_x": col_x, "column_y": col_y}, dataset=dataset)
    trace.append({"agent": "python_agent", "action": "compute_correlation",
                  "detail": f"columns=({col_x}, {col_y}) error={result.get('error')} result={result.get('result')}"})
    return {**state, "used_python": True, "sql_query": f"python: compute_correlation({col_x}, {col_y})",
            "sql_result": [result["result"]] if result.get("result") else None, "sql_error": result.get("error"),
            "trace": trace, "status": "validating"}
