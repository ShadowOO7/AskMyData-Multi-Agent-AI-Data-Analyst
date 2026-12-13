"""
MCP server: get_schema + execute_sql over stdio, for ONE dataset chosen by the
DATAPILOT_DATASET environment variable (default "sales"), or an
uploaded file given by DATAPILOT_DATA_PATH + DATAPILOT_TABLE.

All real logic lives in app/guardrail.py (static validator) and app/sql_executor.py
(read-only, locked-down DuckDB). This file is only the MCP wrapper, so the same code
path is unit-tested without MCP and exercised end-to-end through MCP in
tests/test_guardrail_mcp.py.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # make `app` importable in the subprocess

from mcp.server.fastmcp import FastMCP  # noqa: E402

from app.datasets import spec_from_env  # noqa: E402
from app.sql_executor import SQLExecutor  # noqa: E402

mcp = FastMCP("sql-tool-server")
_executor = None


def _get() -> SQLExecutor:
    global _executor
    if _executor is None:
        _executor = SQLExecutor(spec_from_env())
    return _executor


@mcp.tool()
def get_schema() -> dict:
    """Return the table name and column names/types for the loaded dataset."""
    return _get().schema()


@mcp.tool()
def execute_sql(query: str) -> dict:
    """Execute ONE read-only SELECT/WITH query and return rows.

    Anything else (DDL/DML, multiple statements, file or network access, engine
    introspection) is rejected before execution, and the engine itself is read-only
    with external access disabled. Results are capped in rows and wall-clock time.
    """
    r = _get().execute(query)
    return {k: r[k] for k in ("error", "rows", "truncated", "blocked", "category")}


if __name__ == "__main__":
    mcp.run(transport="stdio")
