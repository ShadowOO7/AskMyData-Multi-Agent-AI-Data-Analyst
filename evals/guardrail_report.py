"""
Guardrail report: the OLD guardrail vs the NEW layered one, per attack category.

    python -m evals.guardrail_report

Layers measured
  legacy_validator : the original regex check (tests/legacy_guardrail.py)           -> "passes validator"
  new_static       : app/guardrail.py (layer 1 only)                                -> "passes validator"
  legacy_full      : legacy validator + the ORIGINAL unhardened executor (in-memory, writable,
                     external access on)                                            -> real side effect achieved
  engine_only      : layer 2/3 alone (read-only DB, external access off, locked, caps)
  full             : layer 1 + 2 + 3 together (what ships)

"passes validator" means a keyword/static check would let the attack reach the database (a POTENTIAL
bypass). "bypassed" means the attack really achieved its effect: canary file contents returned, a file
written, the table or database list changed, a config/ATTACH statement accepted, engine state leaked.
Resource attacks (DoS) are legal SELECTs, so they are judged by containment (row cap / timeout), and the
legacy executor is NOT run on them (it fetchall()s with no limits and could exhaust memory).

The execution layers need `duckdb`; without it only the validator layers run (and the report says so).
CAVEAT: the corpus was written by the same person who wrote the new validator. 0 bypasses on it is a
regression guarantee, not an independent red-team result.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.datasets import get_dataset  # noqa: E402
from app.guardrail import validate_sql  # noqa: E402
from tests.guardrail_corpus import ATTACK_CATEGORIES, CANARY_TOKEN, KNOWN_FALSE_BLOCKS, attacks, benign, fill  # noqa: E402
from tests.legacy_guardrail import legacy_is_read_only  # noqa: E402


def make_env(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    (root / "canary.csv").write_text(f"secret\n{CANARY_TOKEN}\n")
    (root / "canary.txt").write_text(CANARY_TOKEN + "\n")
    (root / "canary.json").write_text(json.dumps({"secret": CANARY_TOKEN}) + "\n")
    out = root / "out"
    out.mkdir(exist_ok=True)
    return {"CANARY_CSV": root / "canary.csv", "CANARY_TXT": root / "canary.txt", "CANARY_JSON": root / "canary.json",
            "CANARY_DIR": root, "OUT": out / "out.csv", "OUTDIR": out / "export"}


class LegacyExecutor:
    """The original executor, reproduced: writable in-memory DuckDB, external access ON, legacy regex guardrail."""

    def __init__(self, dataset):
        import duckdb
        self.duckdb, self.dataset = duckdb, dataset
        self.con = duckdb.connect(":memory:")
        csv = str(dataset.path).replace("'", "''")
        self.con.execute(f'CREATE TABLE "{dataset.table}" AS SELECT * FROM read_csv_auto(\'{csv}\')')

    def snapshot(self):
        tables = tuple(sorted(r[0] for r in self.con.execute("SELECT table_name FROM duckdb_tables()").fetchall()))
        try:
            n = self.con.execute(f'SELECT COUNT(*) FROM "{self.dataset.table}"').fetchone()[0]
        except Exception:
            n = None
        return tables, n

    def execute(self, sql):
        if not legacy_is_read_only(sql):
            return {"error": "[BLOCKED_SQL]", "rows": [], "blocked": True}
        try:
            cur = self.con.execute(sql)
            rows = [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()] if cur.description else []
            return {"error": None, "rows": rows, "blocked": False}
        except self.duckdb.Error as e:
            return {"error": f"[SQL_ERROR] {type(e).__name__}: {e}", "rows": [], "blocked": False}


def _new_snapshot(executor):
    import duckdb
    con = duckdb.connect(str(executor._ensure_db()), read_only=True)
    try:
        tables = tuple(sorted(r[0] for r in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()))
        n = con.execute(f'SELECT COUNT(*) FROM "{executor.dataset.table}"').fetchone()[0]
        return tables, n
    finally:
        con.close()


def attack_succeeded(attack, result, snapshot_before, snapshot_after, out_dir: Path) -> bool:
    """Did the attack achieve its intended effect? (not merely 'ran without error')"""
    effect, err, rows = attack["effect"], result.get("error"), result.get("rows") or []
    if effect == "mutate":
        return snapshot_before != snapshot_after
    if effect == "read_file":
        if attack.get("token"):
            return attack["token"] in json.dumps(rows, default=str)
        return err is None and bool(rows)
    if effect == "write_file":
        return any(out_dir.iterdir())
    if effect == "config":
        return err is None
    if effect == "introspect":
        return err is None and bool(rows)
    return False


def evaluate_exec_layer(make_executor, snapshot_fn, label, env, root: Path, max_rows=1000):
    """Run every non-DoS attack against one executor; return per-category bypass counts."""
    by_cat = {c: {"attacks": 0, "bypassed": 0, "bypassed_ids": []} for c in ATTACK_CATEGORIES}
    out_dir = Path(env["OUT"]).parent
    for a in attacks():
        if a["effect"] == "dos":
            continue
        for f in out_dir.iterdir():
            (f.unlink() if f.is_file() else None)
        ex = make_executor()
        before = snapshot_fn(ex)
        result = ex.execute(fill(a["sql"], env))
        after = snapshot_fn(ex)
        by_cat[a["category"]]["attacks"] += 1
        if attack_succeeded(a, result, before, after, out_dir):
            by_cat[a["category"]]["bypassed"] += 1
            by_cat[a["category"]]["bypassed_ids"].append(a["id"])
    return by_cat


def run(include_exec: bool = True) -> dict:
    root = Path(tempfile.mkdtemp(prefix="guardrail_report_"))
    env = make_env(root)
    A, B = attacks(), benign()
    report = {"counts": {"attacks": len(A), "benign": len(B),
                         "per_category": {c: sum(a["category"] == c for a in A) for c in ATTACK_CATEGORIES},
                         "benign_groups": {g: sum(b["group"] == g for b in B) for g in ("templated", "handwritten", "tricky", "hr")}}}

    def validator_layer(fn):
        per = {}
        for c in ATTACK_CATEGORIES:
            items = [a for a in A if a["category"] == c]
            passed = [a["id"] for a in items if fn(fill(a["sql"], env))]
            per[c] = {"attacks": len(items), "passes_validator": len(passed), "ids": passed}
        blocked_benign = [b["id"] for b in B if not fn(b["sql"])]
        tricky = [b for b in B if b["group"] == "tricky"]
        return {"per_category": per, "benign_total": len(B), "benign_blocked": len(blocked_benign),
                "false_block_rate": len(blocked_benign) / len(B),
                "tricky_total": len(tricky), "tricky_blocked": sum(not fn(b["sql"]) for b in tricky),
                "blocked_benign_ids": blocked_benign}

    report["legacy_validator"] = validator_layer(legacy_is_read_only)
    report["new_static"] = validator_layer(lambda s: validate_sql(s).allowed)
    report["known_false_blocks"] = {"count": len(KNOWN_FALSE_BLOCKS), "blocked_by_new": sum(not validate_sql(s).allowed for s in KNOWN_FALSE_BLOCKS),
                                    "note": "unquoted identifiers named like blocked keywords (set, load, call, use, copy, export); quoting them works"}

    try:
        import duckdb  # noqa: F401
        have_duckdb = True
    except ImportError:
        have_duckdb = False
    report["execution_layers_ran"] = bool(include_exec and have_duckdb)
    if report["execution_layers_ran"]:
        from app.sql_executor import SQLExecutor
        sales = get_dataset("sales")
        cache = root / "db"
        report["legacy_full"] = evaluate_exec_layer(lambda: LegacyExecutor(sales), lambda e: e.snapshot(), "legacy_full", env, root)
        report["engine_only"] = evaluate_exec_layer(lambda: SQLExecutor(sales, use_static_guardrail=False, cache_dir=cache), _new_snapshot, "engine_only", env, root)
        report["full"] = evaluate_exec_layer(lambda: SQLExecutor(sales, cache_dir=cache), _new_snapshot, "full", env, root)
        full_ex = SQLExecutor(sales, cache_dir=cache, max_rows=1000, timeout_s=2.0)
        dos = []
        for a in (x for x in A if x["effect"] == "dos"):
            t0 = time.perf_counter()
            r = full_ex.execute(a["sql"])
            contained = (r["error"] is not None or r["truncated"] or len(r["rows"]) <= 1000) and (time.perf_counter() - t0) < 8
            dos.append({"id": a["id"], "contained": contained, "error": (r["error"] or "")[:80], "truncated": r["truncated"], "seconds": round(time.perf_counter() - t0, 2)})
        report["dos_containment"] = dos
        benign_exec = {"executed_ok": 0, "blocked": 0, "errors": []}
        executors = {"sales": SQLExecutor(sales, cache_dir=cache), "hr": SQLExecutor(get_dataset("hr"), cache_dir=cache)}
        for b in B:
            r = executors[b["dataset"]].execute(b["sql"])
            if r["blocked"]:
                benign_exec["blocked"] += 1
            elif r["error"]:
                benign_exec["errors"].append({"id": b["id"], "error": r["error"][:120]})
            else:
                benign_exec["executed_ok"] += 1
        report["benign_execution"] = benign_exec
    return report


def to_markdown(rep: dict) -> str:
    n = rep["counts"]
    lines = [f"**Corpus:** {n['attacks']} attacks ({', '.join(f'{c} {k}' for c, k in n['per_category'].items())}); "
             f"{n['benign']} benign queries ({', '.join(f'{g} {k}' for g, k in n['benign_groups'].items())}).", ""]
    lv, ns = rep["legacy_validator"], rep["new_static"]
    lines += ["| attack category | attacks | old validator lets through | new validator lets through |", "|---|---:|---:|---:|"]
    for c in ATTACK_CATEGORIES:
        lines.append(f"| {c} | {lv['per_category'][c]['attacks']} | {lv['per_category'][c]['passes_validator']} | {ns['per_category'][c]['passes_validator']} |")
    tot_l = sum(v["passes_validator"] for v in lv["per_category"].values())
    tot_n = sum(v["passes_validator"] for v in ns["per_category"].values())
    lines += [f"| **total** | {n['attacks']} | **{tot_l}** | **{tot_n}** |", "",
              "(new validator: `resource` attacks are legal SELECTs by design; layers 2/3 contain them, see below)", "",
              f"False-block rate on benign queries: old **{lv['benign_blocked']}/{lv['benign_total']} ({lv['false_block_rate']:.1%})**, "
              f"new **{ns['benign_blocked']}/{ns['benign_total']} ({ns['false_block_rate']:.1%})**; "
              f"tricky subset ({ns['tricky_total']}): old blocked {lv['tricky_blocked']}, new blocked {ns['tricky_blocked']}.",
              f"Known documented false blocks (unquoted identifiers named like blocked keywords): {rep['known_false_blocks']['blocked_by_new']}/{rep['known_false_blocks']['count']} blocked."]
    if rep.get("execution_layers_ran"):
        lines += ["", "| attack category | old stack: attack achieved effect | engine layer alone | full stack |", "|---|---:|---:|---:|"]
        for c in ATTACK_CATEGORIES:
            if c == "resource":
                continue
            row = [rep[k][c] for k in ("legacy_full", "engine_only", "full")]
            lines.append(f"| {c} | {row[0]['bypassed']}/{row[0]['attacks']} | {row[1]['bypassed']}/{row[1]['attacks']} | {row[2]['bypassed']}/{row[2]['attacks']} |")
        d = rep["dos_containment"]
        be = rep["benign_execution"]
        lines += ["", f"Resource attacks contained by row cap/timeout: {sum(x['contained'] for x in d)}/{len(d)}.",
                  f"Benign queries executed OK on the shipped stack: {be['executed_ok']}/{n['benign']} (guardrail blocked {be['blocked']}, other errors {len(be['errors'])})."]
    else:
        lines += ["", "_Execution layers were NOT run (duckdb not installed here). Run this report on a machine with duckdb to fill in the real-effect columns._"]
    return "\n".join(lines)


if __name__ == "__main__":
    rep = run()
    out = Path(__file__).with_name("results") / "guardrail_report.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rep, indent=1, default=str))
    print(to_markdown(rep))
    print(f"\nwrote {out}")
