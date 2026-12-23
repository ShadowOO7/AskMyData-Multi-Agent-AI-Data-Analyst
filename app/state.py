"""
Shared state object passed between all agents in the DataPilot graph.
Every key a node returns must be declared here (LangGraph checks this).
"""

from typing import TypedDict, Optional, List, Dict, Any, Literal


class AgentTrace(TypedDict):
    agent: str
    action: str
    detail: str


class GraphState(TypedDict, total=False):
    # ---- input ----
    raw_query: str
    dataset_name: str              # key in app.datasets.DATASETS
    flags: dict                    # PipelineFlags.to_dict() - ablation switches
    run_token: Optional[str]       # opaque id of this run's bring-your-own-key LLM config (never the key itself)

    # ---- memory ----
    business_context: Optional[List[str]]

    # ---- planner output ----
    needs_sql: bool
    needs_python: bool
    correlation_route: bool        # deterministic keyword route -> Python Agent
    needs_chart: bool
    plan: List[str]

    # ---- sql agent output ----
    schema_info: Optional[str]
    schema_columns: Optional[List[str]]
    sql_query: Optional[str]
    sql_result: Optional[List[Dict[str, Any]]]
    sql_error: Optional[str]
    sql_truncated: Optional[bool]
    guardrail_blocked: Optional[bool]
    not_computable: Optional[bool]
    sql_retry_count: int
    attempts: List[Dict[str, Any]]  # one record per SQL attempt (sql, error, validated, ...)

    # ---- python agent output ----
    python_code: Optional[str]
    python_result: Optional[Any]
    python_error: Optional[str]
    used_python: Optional[bool]

    # ---- validator output ----
    validated: Optional[bool]
    validation_notes: Optional[str]
    missing_columns: Optional[List[str]]

    # ---- chart output ----
    chart_spec: Optional[dict]
    chart_path: Optional[str]
    chart_error: Optional[str]

    # ---- interpreter output ----
    final_answer: Optional[str]
    narration_check: Optional[Dict[str, Any]]

    # ---- control / observability ----
    status: Literal["pending", "planning", "querying", "validating", "interpreting", "done", "rejected"]
    trace: List[AgentTrace]
    iteration_count: int
    interactive: bool
    stop_retry: bool
    snapshot: bool
    previous: Optional[dict]
    metrics: list[dict]
    evidence: list[str]
