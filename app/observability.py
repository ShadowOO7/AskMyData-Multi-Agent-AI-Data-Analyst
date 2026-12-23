"""Local metric traces and optional Langfuse callbacks."""

import json
import os
import time
from pathlib import Path

_TRACE_DIR = Path(__file__).parent.parent / "outputs" / "traces"


def _is_json_safe(v) -> bool:
    try:
        json.dumps(v, default=str)
        return True
    except TypeError:
        return False


def save_trace(state: dict, query_name: str) -> str:
    """Write only operational metrics to outputs/traces/<timestamp>_<name>.json.
    Never raises — a broken trace write shouldn't take down the run."""
    try:
        _TRACE_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = "".join(c if c.isalnum() else "_" for c in query_name)[:50]
        filename = f"{int(time.time() * 1000)}_{safe_name}.json"
        path = _TRACE_DIR / filename
        safe_state = {
            k: v
            for k, v in state.items()
            if k in {"status", "metrics", "validated", "sql_retry_count"}
        }
        with open(path, "w") as f:
            json.dump(safe_state, f, indent=2, default=str)
        return str(path)
    except Exception as e:
        return f"[TRACE_WRITE_FAILED] {type(e).__name__}: {e}"


def get_langfuse_handler():
    """Returns a Langfuse callback handler if credentials are configured,
    else None. Never raises — Langfuse is an optional enhancement, not a
    dependency of the pipeline running at all."""
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return None
    try:
        from langfuse.langchain import CallbackHandler

        return CallbackHandler()
    except Exception:
        return None
