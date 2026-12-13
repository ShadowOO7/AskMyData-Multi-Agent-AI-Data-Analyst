import json

import pytest

from evals.metrics import (aggregate, bootstrap_ci, first_attempt_failed, load_trace_runs, median, percentile, recovery_stats)


def test_percentiles():
    assert percentile([1, 2, 3, 4, 5], 50) == 3 and median([1, 2, 3, 4]) == 2.5
    assert percentile([10], 95) == 10
    assert percentile([0, 100], 95) == pytest.approx(95.0)


def test_bootstrap_is_deterministic_and_brackets_the_mean():
    vals = [1.0] * 30 + [0.0] * 10
    assert bootstrap_ci(vals, seed=3) == bootstrap_ci(vals, seed=3)
    lo, hi = bootstrap_ci(vals)
    assert lo < 0.75 < hi


def test_first_attempt_failed_rules():
    assert first_attempt_failed([{"error": "boom"}])
    assert first_attempt_failed([{"error": None, "missing_columns": ["discount"]}])
    assert not first_attempt_failed([{"error": None, "missing_columns": None}])
    assert not first_attempt_failed([{"error": "declined", "not_computable": True}])
    assert not first_attempt_failed([]) and not first_attempt_failed(None)


def test_recovery_stats_z():
    runs = [
        {"attempts": [{"error": "x"}, {"error": None}], "validated": True, "passed": True, "sql_retry_count": 1},     # recovered, correct
        {"attempts": [{"error": "x"}, {"error": None}], "validated": True, "passed": False, "sql_retry_count": 1},    # recovered, wrong answer
        {"attempts": [{"error": "x"}] * 3, "validated": False, "passed": False, "sql_retry_count": 2},                # never recovered
        {"attempts": [{"error": None}], "validated": True, "passed": True, "sql_retry_count": 0},                     # no failure
    ]
    z = recovery_stats(runs)
    assert z["first_attempt_failures"] == 3 and z["recovered_validated"] == 2 and z["recovered_correct"] == 1
    assert z["rate_validated"] == pytest.approx(2 / 3) and z["rate_correct"] == pytest.approx(1 / 3)
    assert recovery_stats([])["rate_validated"] is None


def test_aggregate_summary_fields():
    runs = []
    for qid, cat, passes in [("a", "agg", [1, 1, 1]), ("b", "agg", [1, 0, 1]), ("c", "chart", [0, 0, 0])]:
        for i, p in enumerate(passes):
            runs.append({"id": qid, "category": cat, "passed": bool(p), "repeat": i, "e2e_s": 1.0 + i, "cost_usd": 0.001,
                         "input_tokens": 100, "output_tokens": 20, "narration_check": {"ok": qid != "b", "claims": [[3, "x"]]}})
    s = aggregate(runs)
    assert s["questions"] == 3 and s["runs"] == 9 and s["repeats"] == 3
    assert s["accuracy"] == pytest.approx((1 + 2 / 3 + 0) / 3)
    assert s["by_category"]["agg"]["accuracy"] == pytest.approx(5 / 6) and s["by_category"]["chart"]["accuracy"] == 0.0
    assert s["latency_p50_s"] == 2.0 and s["cost_per_query_usd"] == pytest.approx(0.001)
    assert s["narration_checkable"] == 9 and s["narration_flagged"] == 3


def test_recovery_can_be_pulled_from_trace_logs(tmp_path):
    (tmp_path / "1_a.json").write_text(json.dumps({"attempts": [{"error": "x"}, {"error": None}], "validated": True, "sql_retry_count": 1}))
    (tmp_path / "2_b.json").write_text(json.dumps({"attempts": [{"error": None}], "validated": True}))
    (tmp_path / "3_old.json").write_text(json.dumps({"validated": True}))          # pre-attempts trace: skipped
    (tmp_path / "4_bad.json").write_text("not json")
    runs = load_trace_runs(tmp_path)
    assert len(runs) == 2
    z = recovery_stats(runs)
    assert z["first_attempt_failures"] == 1 and z["recovered_validated"] == 1
