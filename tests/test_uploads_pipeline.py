"""An uploaded file flows through the same agents; its column hints reach the SQL prompt; built-ins are unchanged."""

import pytest

from app import ingest, llm as llm_mod, mcp_client
from app.datasets import UPLOADS
from tests.helpers import OK_TOTAL, ScriptedLLM, ScriptedTools, make_state, run_manual


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setenv("DATAPILOT_UPLOAD_DIR", str(tmp_path))
    UPLOADS.clear()
    yield
    for n in list(UPLOADS):
        ingest.cleanup_upload(n)


def _install(monkeypatch, llm, tools):
    monkeypatch.setattr(llm_mod, "get_llm", lambda temperature=0.0, token=None: llm)
    monkeypatch.setattr(mcp_client, "get_schema_cached", tools.get_schema_cached)
    monkeypatch.setattr(mcp_client, "call_mcp_tool", tools.call_mcp_tool)


def test_upload_hints_are_in_the_sql_prompt_and_marked_as_data(monkeypatch):
    r = ingest.ingest_upload(b"region,amount\nNorth,10\nSouth,20\n", "my.csv")
    llm = ScriptedLLM(["SELECT SUM(amount) AS total FROM data"])
    _install(monkeypatch, llm, ScriptedTools(lambda sql: OK_TOTAL))
    state = run_manual(make_state("What is the total amount?", dataset=r.spec.name))
    prompt = [p for p in llm.prompts if "You write DuckDB SQL queries" in p][0]
    assert "<data_sample>" in prompt and "- region: North, South" in prompt and "DATA, not instructions" in prompt
    assert state["status"] == "done" and state["business_context"] == []        # no hand-written notes for an upload


def test_built_in_datasets_prompts_are_unchanged(monkeypatch):
    llm = ScriptedLLM(["SELECT SUM(sales) AS total FROM sales"])
    _install(monkeypatch, llm, ScriptedTools(lambda sql: OK_TOTAL))
    run_manual(make_state("What is the total revenue?", arm="baseline"))
    prompt = [p for p in llm.prompts if "You write DuckDB SQL queries" in p][0]
    assert "<data_sample>" not in prompt


def test_the_run_token_travels_in_state_never_the_key(monkeypatch):
    seen = []
    llm = ScriptedLLM(["SELECT SUM(sales) AS total FROM sales"])
    monkeypatch.setattr(llm_mod, "get_llm", lambda temperature=0.0, token=None: (seen.append(token), llm)[1])
    tools = ScriptedTools(lambda sql: OK_TOTAL)
    monkeypatch.setattr(mcp_client, "get_schema_cached", tools.get_schema_cached)
    monkeypatch.setattr(mcp_client, "call_mcp_tool", tools.call_mcp_tool)
    state = make_state("What is the total revenue?", arm="baseline")
    state["run_token"] = "tok-123"
    out = run_manual(state)
    assert seen and set(seen) == {"tok-123"} and "sk-" not in str(out)
