"""
Validator Agent

With the validator flag ON it checks, in order: not-computable, execution error, no result,
zero rows, all-NULL rows, and column mismatch (SQL ran fine but ignored a column the question
named, resolved through the dataset's aliases). Each check feeds the retry loop or the
Interpreter's honest-failure path.

With the flag OFF (ablation baseline) only the hard minimum remains: a query that errored or
produced nothing cannot be narrated, so it is still marked invalid; every SEMANTIC check is skipped.
"""

from app.config import PipelineFlags
from app.datasets import default_dataset_name, get_dataset
from app.state import GraphState
from app.utils import mentioned_columns


def _all_values_null(rows: list[dict]) -> bool:
    return bool(rows) and all(v is None for row in rows for v in row.values())


def _annotate(attempts, validated, missing):
    attempts = [dict(a) for a in (attempts or [])]
    if attempts:
        attempts[-1]["validated"] = validated
        attempts[-1]["missing_columns"] = missing
    return attempts


def validator_node(state: GraphState) -> GraphState:
    flags = PipelineFlags.from_state(state)
    trace = list(state.get("trace", []))
    sql_error, sql_result = state.get("sql_error"), state.get("sql_result")
    dataset = state.get("dataset_name") or default_dataset_name()
    missing_columns = None

    if state.get("used_python"):
        validated = not sql_error
        notes = f"OK - python tool returned {len(sql_result or [])} row(s)." if validated else (sql_error or "python tool failed")
    elif state.get("not_computable"):
        validated, notes = False, sql_error or "This cannot be computed from the available data."
    elif sql_error:
        validated, notes = False, f"SQL failed: {sql_error}"
    elif sql_result is None:
        validated, notes = False, "No SQL result present (SQL step may have been skipped)."
    elif not flags.validator:
        validated, notes = True, f"OK (validator disabled) - {len(sql_result)} row(s) returned."
    elif len(sql_result) == 0:
        validated, notes = False, "Query executed but returned zero rows - question may not match the data."
    elif _all_values_null(sql_result):
        validated, notes = False, "Query executed but every value returned was NULL - likely no matching data (e.g. a filter value that doesn't exist)."
    else:
        columns = state.get("schema_columns") or []
        question_cols = mentioned_columns(state["raw_query"], columns, get_dataset(dataset).aliases)
        sql_cols = mentioned_columns(state.get("sql_query") or "", columns)
        missing = [c for c in question_cols if c not in sql_cols]
        if missing:
            validated, missing_columns = False, missing
            notes = f"SQL executed but ignored column(s) the question asked about: {missing}"
        else:
            validated, notes = True, f"OK - {len(sql_result)} row(s) returned."

    trace.append({"agent": "validator", "action": "check_result", "detail": notes})
    return {**state, "validated": validated, "validation_notes": notes, "missing_columns": missing_columns,
            "attempts": _annotate(state.get("attempts"), validated, missing_columns), "trace": trace, "status": "interpreting"}
