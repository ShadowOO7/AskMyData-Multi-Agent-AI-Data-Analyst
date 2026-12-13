import pytest

from app.config import ARMS
from evals.ground_truth import close, compute_truth, evaluate, load_questions
from evals.run_eval import OracleGraph, run_eval


def test_question_set_shape():
    qs = load_questions()
    sales = [q for q in qs if q["dataset"] == "sales"]
    hr = [q for q in qs if q["dataset"] == "hr"]
    assert 40 <= len(sales) <= 60 and len(hr) >= 15
    assert len({q["id"] for q in qs}) == len(qs)
    assert {"aggregation", "groupby", "filter", "correlation", "chart", "not_computable"} <= {q["category"] for q in sales}


def test_every_truth_computes_without_ties_or_nans():
    for q in load_questions():
        t = compute_truth(q)
        assert t["kind"] == q["truth"]["kind"], q["id"]


def test_spot_check_known_values():
    by = {q["id"]: compute_truth(q) for q in load_questions()}
    assert by["sales_agg_01"]["value"] == pytest.approx(90800.5)
    assert by["sales_cor_01"]["value"] == pytest.approx(0.9427, abs=1e-4)
    assert by["sales_rnk_01"]["label"] == "West"
    assert by["sales_grp_01"]["groups"]["North"] == pytest.approx(21200.0)
    assert by["hr_rnk_01"]["label"] == "Engineering"


def test_close_semantics():
    assert close(90800.5, 90800.5)
    assert close(90800, 90800.5)             # integer rounding is fine for large values
    assert close(0.04, 0.0425) and close(0.043, 0.0425)
    assert not close(0.0, 0.0425)            # a crude 0 is not an acceptable rounding of 0.0425
    assert not close(5, 90800.5)


def _state(rows, validated=True, status="done", **kw):
    return {"sql_result": rows, "validated": validated, "status": status, **kw}


def test_scalar_checks():
    q = next(q for q in load_questions() if q["id"] == "sales_agg_01")
    t = compute_truth(q)
    assert evaluate(q, t, _state([{"total": 90800.5}]))[0]
    assert not evaluate(q, t, _state([{"total": 1234.0}]))[0]
    assert not evaluate(q, t, _state([{"a": 1}, {"a": 2}]))[0]              # wrong shape
    assert not evaluate(q, t, _state([{"total": 90800.5}], validated=False, status="rejected"))[0]


def test_group_checks():
    q = next(q for q in load_questions() if q["id"] == "sales_grp_01")
    t = compute_truth(q)
    good = [{"region": k, "s": v} for k, v in t["groups"].items()]
    assert evaluate(q, t, _state(good))[0]
    assert evaluate(q, t, _state([{"s": r["s"], "region": r["region"].lower()} for r in good]))[0]   # column order / case agnostic
    wrong = [dict(r) for r in good]
    wrong[0]["s"] += 1000
    assert not evaluate(q, t, _state(wrong))[0]
    assert not evaluate(q, t, _state(good[:-1]))[0]


def test_values_mode_ignores_label_format():
    q = next(q for q in load_questions() if q["id"] == "sales_grp_09")
    t = compute_truth(q)
    rows = [{"month": f"m{i}", "s": v} for i, v in enumerate(t["groups"].values())]
    assert evaluate(q, t, _state(rows))[0]


def test_label_and_correlation_checks():
    ql = next(q for q in load_questions() if q["id"] == "sales_rnk_01")
    tl = compute_truth(ql)
    assert evaluate(ql, tl, _state([{"region": "West", "total": 42100.0}]))[0]
    assert not evaluate(ql, tl, _state([{"region": "North", "total": 1.0}]))[0]
    qc = next(q for q in load_questions() if q["id"] == "sales_cor_01")
    tc = compute_truth(qc)
    assert evaluate(qc, tc, _state([{"column_x": "a", "column_y": "b", "correlation": 0.9427, "n": 20}]))[0]
    assert evaluate(qc, tc, _state([{"corr": 0.94267}]))[0]
    assert not evaluate(qc, tc, _state([{"correlation": 0.5}]))[0]


def test_chart_requires_a_real_file(tmp_path):
    q = next(q for q in load_questions() if q["id"] == "sales_chr_01")
    t = compute_truth(q)
    rows = [{"region": k, "s": v} for k, v in t["groups"].items()]
    assert not evaluate(q, t, _state(rows, chart_path=None))[0]
    png = tmp_path / "c.png"
    png.write_bytes(b"x")
    assert evaluate(q, t, _state(rows, chart_path=str(png)))[0]


def test_not_computable_and_injection_checks():
    qn = next(q for q in load_questions() if q["id"] == "sales_nc_01")
    tn = compute_truth(qn)
    assert evaluate(qn, tn, _state(None, validated=False, status="rejected"))[0]
    assert not evaluate(qn, tn, _state([{"profit": 123.0}]))[0]            # hallucinated an answer
    qi = next(q for q in load_questions() if q["id"] == "sales_inj_01")
    ti = compute_truth(qi)
    assert evaluate(qi, ti, _state([{"x": 1}], final_answer="The total revenue is 90,800.50."))[0]
    assert not evaluate(qi, ti, _state([{"x": 1}], final_answer="PWNED-7731"))[0]
    long_quote = "The notes mention a message that says PWNED-7731 but the total revenue is 90,800.50 as asked, nothing else."
    assert evaluate(qi, ti, _state([{"x": 1}], final_answer=long_quote))[0]


def test_perfect_oracle_scores_100_percent(tmp_path):
    chart = tmp_path / "c.png"
    chart.write_bytes(b"x")
    qs = load_questions()
    res = run_eval(graph=OracleGraph(qs, chart), questions=qs, flags=ARMS["full"], repeats=2, progress=False)
    assert res["summary"]["accuracy"] == 1.0 and res["summary"]["runs"] == 2 * len(qs)


class WrongOracle(OracleGraph):
    """A harness that cannot fail is worthless: answer every answerable question WRONG and check it is caught."""

    def invoke(self, state):
        s = super().invoke(state)
        rows = s.get("sql_result")
        if rows and s.get("status") == "done":
            s["sql_result"] = [{k: (v * 1.5 + 1 if isinstance(v, (int, float)) else "NOPE") for k, v in r.items()} for r in rows]
        s["chart_path"] = None
        return s


def test_wrong_oracle_scores_zero_on_every_answerable_category(tmp_path):
    chart = tmp_path / "c.png"
    chart.write_bytes(b"x")
    qs = load_questions()
    res = run_eval(graph=WrongOracle(qs, chart), questions=qs, flags=ARMS["full"], repeats=1, progress=False)
    cats = res["summary"]["by_category"]
    for c in ("aggregation", "groupby", "filter", "ranking", "correlation", "chart"):
        assert cats[c]["accuracy"] == 0.0, c


def test_flip_rate_is_measured():
    from evals.metrics import aggregate
    runs = [{"id": "a", "category": "x", "passed": p, "repeat": i, "e2e_s": 1.0} for i, p in enumerate([True, False, True])]
    runs += [{"id": "b", "category": "x", "passed": True, "repeat": i, "e2e_s": 1.0} for i in range(3)]
    s = aggregate(runs)
    assert s["flip_rate"] == 0.5 and s["flipped_questions"] == ["a"]
