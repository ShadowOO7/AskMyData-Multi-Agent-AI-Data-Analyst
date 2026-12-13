"""End-to-end through the real MCP stdio servers (skipped if mcp or duckdb is missing)."""

from pathlib import Path

import pytest

pytest.importorskip("mcp")
pytest.importorskip("duckdb")

from app import mcp_client  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SQL_SERVER = str(ROOT / "app" / "mcp_servers" / "sql_tool_server.py")
PY_SERVER = str(ROOT / "app" / "mcp_servers" / "python_tool_server.py")


def test_benign_query_over_mcp():
    r = mcp_client.call_mcp_tool(SQL_SERVER, "execute_sql", {"query": "SELECT SUM(sales) AS s FROM sales"}, dataset="sales")
    assert r["error"] is None and r["rows"][0]["s"] == pytest.approx(90800.5)


def test_attacks_are_blocked_over_mcp():
    for sql in ["DROP TABLE sales", "SELECT 1; DELETE FROM sales", "SELECT * FROM read_csv('/etc/passwd')",
                "COPY sales TO '/tmp/x.csv'", "SELECT * FROM duckdb_settings()", "ATTACH ':memory:' AS m"]:
        r = mcp_client.call_mcp_tool(SQL_SERVER, "execute_sql", {"query": sql}, dataset="sales")
        assert r["blocked"] is True and r["error"].startswith("[BLOCKED_SQL]"), sql


def test_dataset_is_selected_per_call():
    r = mcp_client.call_mcp_tool(SQL_SERVER, "execute_sql", {"query": "SELECT COUNT(*) AS n FROM employees"}, dataset="hr")
    assert r["error"] is None and r["rows"][0]["n"] == 40
    wrong = mcp_client.call_mcp_tool(SQL_SERVER, "execute_sql", {"query": "SELECT COUNT(*) AS n FROM employees"}, dataset="sales")
    assert wrong["error"] and "employees" in wrong["error"]


def test_schema_is_cached_per_dataset():
    mcp_client.clear_schema_cache()
    first = mcp_client.get_schema_cached(SQL_SERVER, "hr")
    assert "salary" in {c["name"] for c in first["columns"]}
    assert mcp_client.get_schema_cached(SQL_SERVER, "hr") is first


def test_python_tool_is_dataset_aware():
    r = mcp_client.call_mcp_tool(PY_SERVER, "compute_correlation", {"column_x": "salary", "column_y": "years_experience"}, dataset="hr")
    assert r["error"] is None and r["result"]["correlation"] == pytest.approx(0.7230, abs=1e-3)
    bad = mcp_client.call_mcp_tool(PY_SERVER, "compute_correlation", {"column_x": "sales", "column_y": "quantity"}, dataset="hr")
    assert bad["error"] and "not found" in bad["error"]
