from app.narration import check_narration, check_row_count_consistency
from evals.narration_eval import run


def _rows(n, col="order_id"):
    return [{col: i, "total": i * 10.0} for i in range(n)] if col.endswith("_id") else [{col: f"{col}{i}", "total": i * 10.0} for i in range(n)]


def test_the_real_world_failure_is_caught():
    c = check_narration("There are 13 unique orders across different customers.", _rows(20))
    assert not c.ok and (13, "orders") in [(n, w) for n, w, _ in c.mismatches]


def test_correct_counts_pass():
    assert check_narration("There are 20 orders in the result.", _rows(20)).ok
    assert check_narration("Twenty orders were returned.", _rows(20)).ok
    assert check_narration("Across 4 regions, West leads.", [{"region": r, "product": p, "s": 1.0} for r in "ABCD" for p in "xy"]).ok   # distinct regions = 4, rows = 8


def test_other_numbers_are_ignored():
    for text in ["Total quantity is 99 units.", "Revenue reached $42,100.", "Up 18% since last year.", "Order 1005 was the largest."]:
        assert check_narration(text, _rows(20)).ok, text


def test_documented_false_alarm_avoidance():
    assert check_narration("There are twenty-one orders.", _rows(21)).ok
    assert check_narration("In 2024 orders peaked in March.", _rows(20)).ok
    assert check_narration("The top 3 regions are A, B and C.", _rows(4, "region")).ok
    assert check_narration("7 orders have sales above 5000.", _rows(20)).ok


def test_empty_inputs():
    assert check_narration("", _rows(3)).ok and check_narration("There are 5 orders.", []).ok


def test_backcompat_wrapper():
    assert check_row_count_consistency("There are 20 orders.", 20)[0]
    assert not check_row_count_consistency("There are 13 orders.", 20)[0]


def test_detection_rate_on_injected_faulty_narrations():
    r = run()
    assert r["faulty_total"] >= 500
    assert r["recall"] >= 0.95
    assert r["real_world_case_caught"]


def test_false_alarm_rates():
    r = run()
    assert r["false_alarm_rate"] <= 0.01                        # templated correct + distractor narrations
    # adversarial correct narrations written outside the checker's design: known residual false alarms
    assert r["adversarial_correct_flagged"] <= 2, r["adversarial_flagged_examples"]
