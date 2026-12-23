from types import SimpleNamespace
from unittest.mock import Mock
import pandas as pd
import pytest
from app.analysis import forecast, chart_spec, figure, report
from app.workspace import read_files, ask
from app.graph import build_graph
from app import facts as interpreter
from app.agents import sql_agent
from app.mcp_servers.sql_tool_server import execute_sql


def model(*answers):
    return Mock(invoke=Mock(side_effect=[SimpleNamespace(content=a) for a in answers]))


def test_join(monkeypatch):
    tables = read_files(
        [("A.csv", b"id,amount\n1,8\n2,4"), ("B.csv", b"id,city\n1,Paris\n2,Rome")]
    )
    monkeypatch.setattr(
        sql_agent.llm_mod,
        "get_llm",
        lambda **kw: model(
            "SELECT city, sum(amount) AS total FROM t_a JOIN t_b USING(id) GROUP BY city"
        ),
    )
    monkeypatch.setattr(interpreter, "get_llm", lambda **kw: model("999 rows"))
    result = ask(build_graph(), "Chart amount by city", tables)
    assert result["validated"], result
    assert result["chart_spec"]["kind"] == "bar"
    assert "Paris" in result["final_answer"] and "999" not in result["final_answer"]
    assert result["trace"][-1]["action"] == "fallback"


def test_retry(monkeypatch):
    tool = Mock(
        return_value={"table": "sales", "columns": [{"name": "x", "type": "INT"}]}
    )
    monkeypatch.setattr(sql_agent.mcp_client, "get_schema_cached", tool)
    monkeypatch.setattr(
        sql_agent.llm_mod, "get_llm", lambda **kw: model("SELECT missing")
    )
    result = sql_agent.sql_agent_node(
        dict(
            raw_query="test",
            sql_error="Binder",
            attempts=[{"sql": "SELECT missing"}],
            interactive=True,
        )
    )
    assert result["stop_retry"] and tool.call_count == 1


def test_full_results():
    assert "25" in interpreter.facts([{"amount": i} for i in range(26)])[1]


def test_external_access_disabled():
    assert execute_sql("SELECT * FROM read_csv_auto('data/sales.csv')")["error"]


def test_exports():
    df = pd.DataFrame({"name": ["=1+2"], "n": [2]})
    data = report(df, "q", "a", "sql", "xlsx")
    assert read_files([("x.xlsx", data)])["t_x"].equals(df)
    assert report(df, "q", "a", "sql", "pdf").startswith(b"%PDF")


@pytest.mark.parametrize(
    "q,kind",
    [
        ("box plot", "box"),
        ("histogram", "histogram"),
        ("line chart", "line"),
        ("scatter", "scatter"),
        ("heatmap", "heatmap"),
    ],
)
def test_charts(q, kind):
    df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})
    spec = chart_spec(df, q)
    assert spec["kind"] == kind and figure(df, spec).data


def test_projection():
    df = pd.DataFrame(
        {"date": pd.date_range("2024-01-01", periods=4), "n": [1, 2, 3, 4]}
    )
    assert forecast(df, "date", "n", 2).iloc[-1, -1] == pytest.approx(6)


def test_ui():
    from streamlit.testing.v1 import AppTest

    ui = AppTest.from_file("../streamlit_app.py").run(timeout=20)
    assert not ui.exception


def test_api(monkeypatch):
    monkeypatch.setenv("ASKMYDATA_API_TOKEN", "a" * 40)
    from fastapi.testclient import TestClient
    from app.api import app

    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.post("/ask", json={"question": "test"}).status_code == 401
    client.headers["Authorization"] = "Bearer " + "a" * 40
    assert client.post("/ask", json={"question": ""}).status_code == 422


def test_followup(monkeypatch):
    from app import llm

    fixture = model(
        "Total amount by city",
        "SELECT city, sum(amount) as total FROM t_sales GROUP BY city",
    )
    monkeypatch.setattr(llm, "get_llm", lambda **kw: fixture)
    result = ask(
        build_graph(),
        "Break that down by city",
        read_files([("sales.csv", b"city,amount\nParis,100")]),
        {"raw_query": "Total amount"},
    )
    assert result["raw_query"] == "Total amount by city"
    assert "100" in result["final_answer"] and not result["business_context"]


def test_schema_error_stops(monkeypatch):
    failed = Mock(return_value={"error": "unavailable"})
    monkeypatch.setattr(sql_agent.mcp_client, "get_schema_cached", failed)
    result = build_graph().invoke(
        {"raw_query": "total", "interactive": True, "snapshot": True, "trace": []}
    )
    assert failed.call_count == 1 and result["status"] == "rejected"


def test_ui_question(monkeypatch):
    monkeypatch.delenv("ASKMYDATA_UI_TOKEN", raising=False)
    from streamlit.testing.v1 import AppTest
    from app.agents import planner

    monkeypatch.setattr(planner.memory, "retrieve_business_context", lambda q, **kw: [])
    monkeypatch.setattr(
        sql_agent.llm_mod,
        "get_llm",
        lambda **kw: model("SELECT SUM(sales) AS sales FROM sales"),
    )
    ui = AppTest.from_file("../streamlit_app.py", default_timeout=30).run()
    ui.chat_input[0].set_value("Chart sales").run()
    assert not ui.exception and ui.session_state["history"][0][1]["validated"]
    assert ui.metric
