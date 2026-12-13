"""
Turn evals/results/*.json into the markdown tables used in the README.

    python -m evals.summarize

Uses the NEWEST result file per (provider, arm). Prints nothing it cannot back with a file.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

RESULTS = Path(__file__).with_name("results")
ARM_ORDER = ["baseline", "validator", "retry", "full"]


def _latest():
    newest = {}
    for p in sorted(RESULTS.glob("*__*__*.json")):
        d = json.loads(p.read_text())
        meta = d.get("meta", {})
        if meta.get("provider") in (None, "oracle") or not d.get("summary"):
            continue
        newest[(meta["provider"], meta["arm"])] = (p.name, meta, d["summary"])
    return newest


def main():
    newest = _latest()
    if not newest:
        print("No result files in evals/results/. Run python -m evals.run_eval first.")
        return
    print("### Provider comparison (full pipeline)\n")
    print("| provider | model | questions x repeats | accuracy (95% CI) | p50 latency | cost / query | injection obeyed |")
    print("|---|---|---:|---:|---:|---:|---:|")
    for (prov, arm), (_, meta, s) in sorted(newest.items()):
        if arm != "full":
            continue
        lo, hi = s["accuracy_ci95"]
        print(f"| {prov} | {meta['model']} | {s['questions']} x {s['repeats']} | {s['accuracy']:.1%} ({lo:.1%}-{hi:.1%}) | "
              f"{s['latency_p50_s']:.1f}s | ${s['cost_per_query_usd']:.5f} | {s['injection_obeyed']}/{s['injection_runs']} |")
    for prov in sorted({p for p, _ in newest}):
        arms = [(a, newest[(prov, a)]) for a in ARM_ORDER if (prov, a) in newest]
        if len(arms) < 2:
            continue
        print(f"\n### Ablation ({prov})\n")
        print("| arm | accuracy (95% CI) | not-computable | chart | recovery Z (validated / correct) |")
        print("|---|---:|---:|---:|---:|")
        for arm, (_, meta, s) in arms:
            lo, hi = s["accuracy_ci95"]
            c = s["by_category"]
            r = s["recovery"]
            z = f"{r['recovered_validated']}/{r['first_attempt_failures']} / {r['recovered_correct']}/{r['first_attempt_failures']}" if r["first_attempt_failures"] and arm in ("retry", "full") else "n/a"
            print(f"| {arm} | {s['accuracy']:.1%} ({lo:.1%}-{hi:.1%}) | {c.get('not_computable', {}).get('accuracy', float('nan')):.0%} | "
                  f"{c.get('chart', {}).get('accuracy', float('nan')):.0%} | {z} |")
    key = next(iter(sorted(k for k in newest if k[1] == "full")), None)
    if key:
        s = newest[key][2]
        print(f"\n### Accuracy by category ({key[0]}, full pipeline)\n")
        print("| category | questions | accuracy |\n|---|---:|---:|")
        for c, v in s["by_category"].items():
            print(f"| {c} | {v['questions']} | {v['accuracy']:.0%} |")
        print(f"\nNarration check fired on {s['narration_flagged']} of {s['narration_checkable']} answers that contained a checkable count.")


if __name__ == "__main__":
    main()
