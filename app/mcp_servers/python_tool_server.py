"""
MCP server: fixed, safe pandas statistics for ONE dataset (DATAPILOT_DATASET).

Deliberately NOT arbitrary code execution (no exec of LLM output): only compute_correlation
and compute_stat, with column names validated against the dataset.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402

from app.datasets import spec_from_env  # noqa: E402

mcp = FastMCP("python-tool-server")
_NUMERIC_STATS = {"mean", "median", "std", "min", "max", "sum", "count"}


def _load_df() -> pd.DataFrame:
    return pd.read_csv(spec_from_env().path)


@mcp.tool()
def compute_correlation(column_x: str, column_y: str) -> dict:
    """Compute the Pearson correlation between two numeric columns.

    Args:
        column_x: first column name (must exist in the dataset and be numeric).
        column_y: second column name (must exist in the dataset and be numeric).
    """
    df = _load_df()
    for col in (column_x, column_y):
        if col not in df.columns:
            return {"error": f"[PYTHON_ERROR] Column '{col}' not found. Available: {list(df.columns)}", "result": None}
        if not pd.api.types.is_numeric_dtype(df[col]):
            return {"error": f"[PYTHON_ERROR] Column '{col}' is not numeric.", "result": None}
    corr = df[column_x].corr(df[column_y])
    return {"error": None, "result": {
        "column_x": column_x, "column_y": column_y,
        "correlation": round(float(corr), 4), "n": int(df[[column_x, column_y]].dropna().shape[0]),
    }}


@mcp.tool()
def compute_stat(column: str, stat: str) -> dict:
    """Compute a simple statistic (mean/median/std/min/max/sum/count) for a numeric column."""
    df = _load_df()
    if column not in df.columns:
        return {"error": f"[PYTHON_ERROR] Column '{column}' not found. Available: {list(df.columns)}", "result": None}
    if stat not in _NUMERIC_STATS:
        return {"error": f"[PYTHON_ERROR] Unsupported stat '{stat}'. Allowed: {sorted(_NUMERIC_STATS)}", "result": None}
    if not pd.api.types.is_numeric_dtype(df[column]) and stat != "count":
        return {"error": f"[PYTHON_ERROR] Column '{column}' is not numeric.", "result": None}
    value = getattr(df[column], stat)()
    return {"error": None, "result": {"column": column, "stat": stat, "value": round(float(value), 4)}}


if __name__ == "__main__":
    mcp.run(transport="stdio")
