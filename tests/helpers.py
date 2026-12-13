"""Fakes that let the whole agent pipeline run with NO LLM and NO MCP/DuckDB."""

from app import llm as llm_mod
from app import mcp_client
from app import memory
from app.agents.chart_agent import chart_agent_node
from app.agents.interpreter import interpreter_node
from app.agents.planner import planner_node
from app.agents.python_agent import python_agent_node
from app.agents.sql_agent import sql_agent_node
from app.agents.validator import validator_node
from app.config import ARMS, PipelineFlags
from app.pipeline import initial_state
from app.routers import route_after_planning, route_after_validation

SALES_COLUMNS = [("order_id", "BIGINT"), ("customer_id", "VARCHAR"), ("product", "VARCHAR"), ("region", "VARCHAR"),
                 ("category", "VARCHAR"), ("sales", "DOUBLE"), ("quantity", "BIGINT"), ("discount", "DOUBLE"), ("order_date", "DATE")]
OK_TOTAL = {"error": None, "rows": [{"total": 90800.5}], "blocked": False, "truncated": False}
BAD_SQL = {"error": "[SQL_ERROR] BinderException: broken", "rows": [], "blocked": False, "truncated": False}


class Resp:
    def __init__(self, content):
        self.content = content


class ScriptedLLM:
    """Answers by prompt type. SQL-generation answers come from `sql_responses` in order (last one repeats)."""

    def __init__(self, sql_responses, narration="The total is 90,800.50.", failure="I could not answer that.", not_computable_if=None):
        self.sql_responses, self.narration, self.failure = list(sql_responses), narration, failure
        self.not_computable_if = not_computable_if
        self.sql_calls, self.prompts = 0, []

    def invoke(self, prompt):
        self.prompts.append(prompt)
        if "A data query failed" in prompt:
            return Resp(self.failure)
        if "explaining a data query result" in prompt:
            return Resp(self.narration)
        if "You write DuckDB SQL queries" in prompt:
            if self.not_computable_if and self.not_computable_if in prompt:
                return Resp("NOT_COMPUTABLE")
            i = min(self.sql_calls, len(self.sql_responses) - 1)
            self.sql_calls += 1
            return Resp(self.sql_responses[i])
        raise AssertionError(f"unexpected prompt: {prompt[:80]}")


class ScriptedTools:
    """Stands in for the MCP client. `sql_handler(sql) -> result dict`."""

    def __init__(self, sql_handler, correlation=0.9427, chart_path="/tmp/fake_chart.png"):
        self.sql_handler, self.correlation, self.chart_path = sql_handler, correlation, chart_path
        self.executed = []

    def get_schema_cached(self, server, dataset):
        return {"table": "sales", "columns": [{"name": n, "type": t} for n, t in SALES_COLUMNS]}

    def call_mcp_tool(self, server, tool, arguments, dataset=None):
        if tool == "execute_sql":
            self.executed.append(arguments["query"])
            return self.sql_handler(arguments["query"])
        if tool == "compute_correlation":
            return {"error": None, "result": {"column_x": arguments["column_x"], "column_y": arguments["column_y"], "correlation": self.correlation, "n": 20}}
        if tool == "generate_bar_chart":
            return {"error": None, "path": self.chart_path}
        raise AssertionError(f"unexpected tool {tool}")


def install(monkeypatch, llm, tools, memory_notes=None, memory_calls=None):
    monkeypatch.setattr(llm_mod, "get_llm", lambda temperature=0.0, token=None: llm)
    monkeypatch.setattr(mcp_client, "get_schema_cached", tools.get_schema_cached)
    monkeypatch.setattr(mcp_client, "call_mcp_tool", tools.call_mcp_tool)

    def fake_retrieve(question, dataset="sales", **kw):
        if memory_calls is not None:
            memory_calls.append(question)
        return list(memory_notes or [])
    monkeypatch.setattr(memory, "retrieve_business_context", fake_retrieve)


def run_manual(state):
    """Mirror of app/graph.py's topology using the same node + router functions (no LangGraph needed)."""
    s = planner_node(state)
    s = python_agent_node(s) if route_after_planning(s) == "python" else sql_agent_node(s)
    for _ in range(10):
        s = validator_node(s)
        nxt = route_after_validation(s)
        if nxt == "retry":
            s = sql_agent_node(s)
            continue
        if nxt == "chart":
            s = chart_agent_node(s)
        break
    return interpreter_node(s)


def make_state(question, arm="full", dataset="sales", **flag_overrides):
    flags = ARMS[arm]
    if flag_overrides:
        flags = PipelineFlags(**{**flags.to_dict(), **flag_overrides})
    return initial_state(question, dataset, flags)
