"""
MCP server: exposes `get_schema` and `execute_sql` tools over stdio,
backed by an in-memory DuckDB instance loaded from data/sales.csv.

SAFETY: execute_sql only allows read-only statements. This check lives
here (server-side, at the tool boundary) rather than trusting the agent
to only ever generate safe SQL — the LLM's SQL is untrusted input.
A stronger prompt-injection-aware guardrail (checking the *question*,
not just the generated SQL) is added in step 4.
"""

import json
import os
import re
from pathlib import Path

import duckdb
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("sql-tool-server")

_DATA_PATH = Path(__file__).parent.parent.parent / "data" / "sales.csv"
_TABLE_NAME = "sales"

_BLOCKED_KEYWORDS = [
    "drop",
    "delete",
    "update",
    "insert",
    "alter",
    "create",
    "truncate",
    "attach",
    "copy",
    "pragma",
    "install",
    "load",
    "grant",
    "revoke",
    "call",
    "export",
    "import",
]


def _get_connection():
    con = duckdb.connect(database=":memory:")
    folder = os.getenv("DP_SNAPSHOT")
    if folder:
        for path in sorted(Path(folder).glob("t_*.parquet")):
            if re.fullmatch("t_[a-z0-9_]+", path.stem):
                con.execute(
                    f"CREATE TABLE {path.stem} AS FROM read_parquet(?)", [str(path)]
                )
    else:
        con.execute("CREATE TABLE sales AS FROM read_csv_auto(?)", [str(_DATA_PATH)])
    con.execute("SET enable_external_access=false")
    con.execute("SET memory_limit='512MB'")
    con.execute("SET threads=2")
    con.execute("SET lock_configuration=true")
    return con


def _is_read_only(sql: str) -> tuple[bool, str]:
    """Very deliberately conservative: allow only SELECT/WITH statements,
    single statement only (no semicolon-chaining), and reject any blocked
    keyword anywhere in the string (catches subqueries/CTEs too)."""
    stripped = sql.strip().rstrip(";").strip()
    lowered = stripped.lower()

    if not (lowered.startswith("select") or lowered.startswith("with")):
        return False, "Only SELECT/WITH statements are allowed."

    if ";" in stripped:
        return False, "Multiple statements are not allowed."

    for kw in _BLOCKED_KEYWORDS:
        if re.search(rf"\b{kw}\b", lowered):
            return False, f"Blocked keyword detected: {kw}"

    return True, ""


@mcp.tool()
def get_schema() -> dict:
    """Return the table name and column names/types for the loaded dataset."""
    con = _get_connection()
    try:
        names = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
        columns = [
            dict(table=name, name=r[0], type=r[1])
            for name in names
            for r in con.execute(f"DESCRIBE {name}").fetchall()
        ]
        return {"table": ", ".join(names), "columns": columns}
    finally:
        con.close()


@mcp.tool()
def execute_sql(query: str) -> dict:
    """Execute a read-only SQL query against the 'sales' table and return rows.

    Args:
        query: a single SELECT/WITH statement. DROP/DELETE/UPDATE/INSERT/
               ALTER/CREATE and other mutating or multi-statement SQL are
               rejected before execution.
    """
    if len(query) > 16000:
        return {"error": "[BLOCKED_SQL] Query too long", "rows": []}
    ok, reason = _is_read_only(query)
    if not ok:
        return {"error": f"[BLOCKED_SQL] {reason}", "rows": []}

    con = _get_connection()
    try:
        statements = con.extract_statements(query)
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            return {"error": "[BLOCKED_SQL] Expected one SELECT", "rows": []}
        result = con.execute(query)
        cols = [d[0] for d in result.description]
        if len(set(cols)) != len(cols):
            return {"error": "Use unique aliases for output columns.", "rows": []}
        rows = []
        size = 0
        while len(rows) <= 5000:
            row = result.fetchone()
            if row is None:
                break
            item = dict(zip(cols, row))
            size += len(json.dumps(item, default=str))
            if size > 2_000_000 or len(cols) > 200:
                return {"error": "Too many bytes or columns", "rows": []}
            rows.append(item)
        if len(rows) > 5000:
            return {
                "error": "Too many rows. Ask for a filter or aggregation.",
                "rows": [],
            }
        return {"error": None, "rows": rows}
    except Exception as e:
        return {"error": f"[SQL_ERROR] {type(e).__name__}", "rows": []}
    finally:
        con.close()


if __name__ == "__main__":
    mcp.run(transport="stdio")
