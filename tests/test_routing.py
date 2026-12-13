import pytest

from app.routing import decide_route
from evals.ground_truth import load_questions

CASES = [
    ("What is the correlation between discount and quantity sold?", True, False),
    ("How do quantity and sales correlate?", True, False),
    ("What is the relationship between discount and quantity?", True, False),
    ("Show me a chart of total sales by region.", False, True),
    ("Plot the total quantity sold by product.", False, True),
    ("Can you graph the number of orders per category?", False, True),
    ("Visualize the average discount by region.", False, True),
    ("Visualise sales by month", False, True),
    ("Chart the correlation of discount and quantity", True, True),
    ("What is the total revenue across all sales?", False, False),
    ("Summarise this paragraph for me", False, False),     # 'graph' inside 'paragraph' must not trigger
    ("What is the plotted-out plan?", False, True),         # documented: prefix match on 'plot'
    ("", False, False),
]


@pytest.mark.parametrize("question,corr,chart", CASES)
def test_route_table(question, corr, chart):
    r = decide_route(question)
    assert (r.correlation_route, r.needs_chart) == (corr, chart)


def test_routing_is_deterministic():
    for q, _, _ in CASES:
        first = decide_route(q)
        assert all(decide_route(q) == first for _ in range(200))


def test_case_insensitive():
    assert decide_route("CORRELATION between A and B").correlation_route
    assert decide_route("SHOW A CHART").needs_chart


def test_eval_questions_route_as_designed():
    no_keyword_correlation = {"sales_cor_06"}   # deliberately phrased without the keyword: SQL CORR() fallback
    for q in load_questions():
        r = decide_route(q["question"])
        if q["category"] == "chart":
            assert r.needs_chart, q["id"]
        else:
            assert not r.needs_chart, q["id"]
        if q["category"] == "correlation" and q["id"] not in no_keyword_correlation:
            assert r.correlation_route, q["id"]
        elif q["category"] != "correlation":
            assert not r.correlation_route, q["id"]
