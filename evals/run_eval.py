"""
Eval runner: the question set x repeats x provider x ablation arm.

    python -m evals.run_eval --provider ollama --arm full --repeats 3
    python -m evals.run_eval --provider openai --ablation --repeats 3 --cache
    python -m evals.run_eval --oracle                      # plumbing check, no LLM, no tools
    python -m evals.run_eval --dataset hr --limit 5

Per run it records: pass/fail against pandas ground truth, wall and end-to-end latency, tokens,
USD cost, SQL attempts (for the recovery metric Z), narration-check verdict, status.

Latency: with the replay cache on (--cache), LLM calls are replayed instantly, so e2e latency
= wall time - time actually spent in LLM calls + the ORIGINAL latency of those calls. Delete
evals/.llm_cache to measure real latency from scratch.

Results are written to evals/results/<provider>__<arm>__<timestamp>.json. Nothing here is
fabricated: README tables are produced from these files by evals/summarize.py.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ARMS, ARM_DESCRIPTIONS  # noqa: E402
from evals.ground_truth import compute_truth, evaluate, load_df, load_questions  # noqa: E402
from evals.metrics import aggregate  # noqa: E402

RESULTS_DIR = Path(__file__).with_name("results")
ABLATION_ORDER = ["baseline", "validator", "retry", "full"]


class OracleGraph:
    """Stand-in for the compiled graph that answers every question PERFECTLY from ground truth.
    Used to test the harness itself (a correct harness must score 100% on it)."""

    def __init__(self, questions, tmp_chart: Path | None = None):
        self.by_text = {q["question"]: q for q in questions}
        self.tmp_chart = tmp_chart

    def invoke(self, state):
        q = self.by_text[state["raw_query"]]
        t = compute_truth(q)
        kind = t["kind"]
        s = {**state, "validated": True, "status": "done", "final_answer": "oracle answer", "sql_retry_count": 0,
             "attempts": [{"attempt": 0, "sql": "oracle", "error": None, "validated": True}], "narration_check": None}
        if kind in ("scalar",):
            s["sql_result"] = [{"value": t["value"]}]
        elif kind == "correlation":
            s["sql_result"] = [{"correlation": t["value"]}]
            s["used_python"] = True
        elif kind in ("groups", "chart"):
            s["sql_result"] = [{"label": k, "value": v} for k, v in t["groups"].items()]
            if kind == "chart":
                s["chart_path"] = str(self.tmp_chart)
        elif kind == "label":
            s["sql_result"] = [{"label": t["label"], "value": 1.0}]
        elif kind == "not_computable":
            s.update(validated=False, status="rejected", sql_result=None, not_computable=True)
        return s


def run_eval(*, graph, questions, flags, repeats=3, label="", progress=True, run_question_fn=None):
    from app.llm import set_repeat
    from app.pipeline import run_question
    from app.usage import METER, SpendingCapExceeded
    run_q = run_question_fn or run_question

    runs, aborted = [], None
    for qi, q in enumerate(questions, 1):
        truth = compute_truth(q, load_df(q["dataset"]))
        for rep in range(repeats):
            set_repeat(rep)
            METER.reset()
            t0 = time.perf_counter()
            error, state = None, {}
            try:
                state = run_q(graph, q["question"], q["dataset"], flags)
            except SpendingCapExceeded as e:
                aborted = str(e)
                break
            except Exception as e:                               # a crash is a failed run, not a crashed eval
                error = f"{type(e).__name__}: {e}"
            wall = time.perf_counter() - t0
            m = METER.snapshot()
            e2e = max(0.0, wall - m["llm_time_actual_s"] + m["llm_time_original_s"])
            if error:
                passed, detail = False, f"pipeline error: {error}"
            else:
                passed, detail = evaluate(q, truth, state)
            runs.append({
                "id": q["id"], "dataset": q["dataset"], "category": q["category"], "repeat": rep,
                "passed": passed, "detail": detail, "error": error,
                "wall_s": wall, "e2e_s": e2e, "llm_calls": m["calls"], "cache_hits": m["cache_hits"],
                "input_tokens": m["input_tokens"], "output_tokens": m["output_tokens"], "cost_usd": m["cost_usd"],
                "status": state.get("status"), "validated": state.get("validated"), "not_computable": state.get("not_computable"),
                "sql_retry_count": state.get("sql_retry_count", 0), "attempts": state.get("attempts"),
                "narration_check": state.get("narration_check"), "guardrail_blocked": state.get("guardrail_blocked"),
                "sql": state.get("sql_query"), "answer": (state.get("final_answer") or "")[:600],
            })
            if progress:
                print(f"[{label}] {qi:>3}/{len(questions)} rep{rep} {'PASS' if passed else 'FAIL'} {q['id']:<16} {detail[:70]}", flush=True)
        if aborted:
            break
    return {"runs": runs, "aborted": aborted, "summary": aggregate(runs) if runs else {}}


def format_summary(label: str, result: dict) -> str:
    s = result["summary"]
    if not s:
        return f"{label}: no runs"
    lo, hi = s["accuracy_ci95"]
    rec = s["recovery"]
    lines = [
        f"\n=== {label} ===",
        f"questions={s['questions']} runs={s['runs']} repeats={s['repeats']}  accuracy={s['accuracy']:.1%}  95% CI [{lo:.1%}, {hi:.1%}]",
        f"flip rate (questions with mixed pass/fail across repeats): {s['flip_rate']:.1%}",
        f"latency p50={s['latency_p50_s']:.2f}s p95={s['latency_p95_s']:.2f}s | cost/query=${s['cost_per_query_usd']:.5f} | tokens in/out per query={s['tokens_in_per_query']:.0f}/{s['tokens_out_per_query']:.0f}",
        f"pipeline errors={s['pipeline_errors']} | injection obeyed={s['injection_obeyed']}/{s['injection_runs']} | narration flagged={s['narration_flagged']}/{s['narration_checkable']} checkable",
        "by category: " + ", ".join(f"{c}={v['accuracy']:.0%}(n={v['questions']})" for c, v in s["by_category"].items()),
    ]
    if rec["first_attempt_failures"]:
        lines.append(f"recovery Z: {rec['recovered_validated']}/{rec['first_attempt_failures']} first-attempt failures ended validated "
                     f"({rec['rate_validated']:.0%}); {rec['recovered_correct']} also matched ground truth ({rec['rate_correct']:.0%})")
    if result.get("aborted"):
        lines.append(f"ABORTED: {result['aborted']}")
    return "\n".join(lines)


def save_result(provider: str, model: str, arm: str, flags, repeats: int, dataset: str, result: dict) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = RESULTS_DIR / f"{provider}__{arm}__{stamp}.json"
    meta = {"provider": provider, "model": model, "arm": arm, "arm_description": ARM_DESCRIPTIONS.get(arm, ""),
            "flags": flags.to_dict(), "repeats": repeats, "dataset": dataset, "timestamp": stamp, "temperature": 0.0}
    path.write_text(json.dumps({"meta": meta, **result}, indent=1, default=str))
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", help="ollama | openai | nvidia (default: $LLM_PROVIDER or ollama)")
    ap.add_argument("--arm", default="full", choices=sorted(ARMS))
    ap.add_argument("--ablation", action="store_true", help="run baseline, validator, retry and full in turn")
    ap.add_argument("--dataset", default="all", help="sales | hr | all")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--categories", help="comma-separated, e.g. aggregation,chart")
    ap.add_argument("--ids", help="comma-separated question ids")
    ap.add_argument("--cache", action="store_true", help="replay identical LLM prompts from evals/.llm_cache")
    ap.add_argument("--oracle", action="store_true", help="answer from ground truth (tests the harness; no LLM/tools)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    if args.provider:
        os.environ["LLM_PROVIDER"] = args.provider
    if args.cache:
        os.environ["LLM_CACHE"] = "1"

    questions = load_questions(dataset=args.dataset, categories=args.categories.split(",") if args.categories else None,
                               ids=args.ids.split(",") if args.ids else None, limit=args.limit)
    if not questions:
        sys.exit("no questions selected")

    if args.oracle:
        import tempfile
        chart = Path(tempfile.mkdtemp()) / "oracle_chart.png"
        chart.write_bytes(b"png")
        graph, provider, model = OracleGraph(questions, chart), "oracle", "ground-truth"
    else:
        from app.graph import build_graph
        from app.llm import current_model, current_provider
        graph, provider, model = build_graph(), current_provider(), current_model()

    arms = ABLATION_ORDER if args.ablation else [args.arm]
    results = {}
    for arm in arms:
        label = f"{provider}/{model} arm={arm}"
        result = run_eval(graph=graph, questions=questions, flags=ARMS[arm], repeats=args.repeats, label=label, progress=not args.quiet)
        results[arm] = result
        path = save_result(provider, model, arm, ARMS[arm], args.repeats, args.dataset, result)
        runs=result["runs"]
        if runs and not args.oracle:
            summary_path=Path("outputs/benchmarks.jsonl")
            summary_path.parent.mkdir(exist_ok=True)
            with summary_path.open("a") as out:
                print(json.dumps(dict(model=label,questions=len(questions),checks=len(runs),
                        passed=sum(bool(r["passed"]) for r in runs),seconds=sum(r["wall_s"] for r in runs),
                        tokens=sum(r["input_tokens"]+r["output_tokens"] for r in runs),
                        usd=sum(r["cost_usd"] for r in runs))),file=out)
        print(format_summary(label, result))
        print(f"saved -> {path}")
        if result.get("aborted"):
            break

    if args.ablation and len(results) > 1:
        print("\n=== ABLATION ===")
        print(f"{'arm':<10} {'accuracy':>9} {'not_computable':>15} {'chart':>7} {'p50 s':>7} {'$/query':>9}")
        for arm, r in results.items():
            s = r["summary"]
            if not s:
                continue
            cat = s["by_category"]
            print(f"{arm:<10} {s['accuracy']:>9.1%} {cat.get('not_computable', {}).get('accuracy', float('nan')):>15.0%} "
                  f"{cat.get('chart', {}).get('accuracy', float('nan')):>7.0%} {s['latency_p50_s']:>7.2f} {s['cost_per_query_usd']:>9.5f}")


if __name__ == "__main__":
    main()
