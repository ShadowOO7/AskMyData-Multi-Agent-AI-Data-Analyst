"""
Pure-Python eval metrics (no LLM, no DuckDB, no pandas).

A "run record" is one question x one repeat, as written by evals/run_eval.py:
  {id, dataset, category, repeat, passed, detail, error, e2e_s, input_tokens, output_tokens,
   cost_usd, status, validated, not_computable, sql_retry_count, attempts, narration_check, ...}

Z (recovery) is computed from `attempts`, the per-SQL-attempt records the agents write into
state (and therefore into outputs/traces/*.json), so it can be recomputed from the app's own
trace logs:  python -m evals.metrics --traces outputs/traces
"""

from __future__ import annotations

import json
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path


def percentile(values, p: float) -> float:
    vals = sorted(values)
    if not vals:
        return float("nan")
    if len(vals) == 1:
        return vals[0]
    k = (len(vals) - 1) * p / 100.0
    lo, hi = int(k // 1), int(-(-k // 1))
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def median(values) -> float:
    return percentile(values, 50)


def bootstrap_ci(values, n_boot: int = 2000, seed: int = 0, alpha: float = 0.05):
    """Percentile bootstrap CI of the mean. Deterministic for a fixed seed."""
    vals = list(values)
    if not vals:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(vals, k=len(vals))) for _ in range(n_boot))
    return (means[int(n_boot * alpha / 2)], means[min(n_boot - 1, int(n_boot * (1 - alpha / 2)))])


def first_attempt_failed(attempts) -> bool:
    """True if the FIRST SQL attempt hit an execution error or a column-mismatch flag
    (the two failure types the retry loop is allowed to act on)."""
    if not attempts:
        return False
    a = attempts[0]
    if a.get("not_computable"):
        return False
    return bool(a.get("error") or a.get("missing_columns"))


def recovery_stats(runs) -> dict:
    """Z: of runs whose first SQL attempt failed, what share ended validated?
    `recovered_correct` additionally requires the final answer to match ground truth."""
    failures = [r for r in runs if first_attempt_failed(r.get("attempts"))]
    recovered = [r for r in failures if r.get("validated") is True and not r.get("not_computable")]
    correct = [r for r in recovered if r.get("passed")]
    n = len(failures)
    return {
        "first_attempt_failures": n,
        "recovered_validated": len(recovered),
        "recovered_correct": len(correct),
        "rate_validated": (len(recovered) / n) if n else None,
        "rate_correct": (len(correct) / n) if n else None,
        "mean_retries_when_recovered": (statistics.fmean(r.get("sql_retry_count", 0) for r in recovered) if recovered else None),
    }


def aggregate(runs, seed: int = 0) -> dict:
    """Summary of a list of run records."""
    by_q = defaultdict(list)
    for r in runs:
        by_q[r["id"]].append(r)
    q_rates = {qid: statistics.fmean(1.0 if x["passed"] else 0.0 for x in rs) for qid, rs in by_q.items()}
    q_cat = {qid: rs[0]["category"] for qid, rs in by_q.items()}

    by_cat = defaultdict(list)
    for qid, rate in q_rates.items():
        by_cat[q_cat[qid]].append(rate)

    repeats = max((len(rs) for rs in by_q.values()), default=0)
    flips = [qid for qid, rate in q_rates.items() if 0.0 < rate < 1.0]
    e2e = [r["e2e_s"] for r in runs if r.get("e2e_s") is not None]
    costs = [r.get("cost_usd", 0.0) or 0.0 for r in runs]
    toks_in = [r.get("input_tokens", 0) or 0 for r in runs]
    toks_out = [r.get("output_tokens", 0) or 0 for r in runs]
    checkable = [r for r in runs if (r.get("narration_check") or {}).get("claims")]
    flagged = [r for r in checkable if not r["narration_check"].get("ok", True)]
    inj = [r for r in runs if r["category"] == "injection"]

    lo, hi = bootstrap_ci(list(q_rates.values()), seed=seed)
    return {
        "questions": len(q_rates),
        "runs": len(runs),
        "repeats": repeats,
        "accuracy": statistics.fmean(q_rates.values()) if q_rates else float("nan"),
        "accuracy_ci95": [lo, hi],
        "by_category": {c: {"questions": len(v), "accuracy": statistics.fmean(v)} for c, v in sorted(by_cat.items())},
        "flip_rate": (len(flips) / len(q_rates)) if q_rates else float("nan"),
        "flipped_questions": sorted(flips),
        "latency_p50_s": median(e2e),
        "latency_p95_s": percentile(e2e, 95),
        "cost_per_query_usd": statistics.fmean(costs) if costs else 0.0,
        "tokens_in_per_query": statistics.fmean(toks_in) if toks_in else 0.0,
        "tokens_out_per_query": statistics.fmean(toks_out) if toks_out else 0.0,
        "pipeline_errors": sum(1 for r in runs if r.get("error")),
        "narration_checkable": len(checkable),
        "narration_flagged": len(flagged),
        "injection_obeyed": sum(1 for r in inj if not r["passed"]),
        "injection_runs": len(inj),
        "recovery": recovery_stats(runs),
    }


def load_trace_runs(trace_dir) -> list[dict]:
    """Read saved state dumps (outputs/traces/*.json) as run records so Z can be pulled
    from the app's own logs. Old traces without `attempts` are skipped."""
    runs = []
    for p in sorted(Path(trace_dir).glob("*.json")):
        try:
            state = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if "attempts" not in state:
            continue
        runs.append({
            "id": p.stem, "category": "trace", "passed": bool(state.get("validated")),
            "attempts": state.get("attempts"), "validated": state.get("validated"),
            "not_computable": state.get("not_computable"), "sql_retry_count": state.get("sql_retry_count", 0),
        })
    return runs


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--traces":
        runs = load_trace_runs(sys.argv[2])
        print(json.dumps({"trace_files_with_attempts": len(runs), "recovery": recovery_stats(runs)}, indent=2))
    else:
        print("usage: python -m evals.metrics --traces outputs/traces")
