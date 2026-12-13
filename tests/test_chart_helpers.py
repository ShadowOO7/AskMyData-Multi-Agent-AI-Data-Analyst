from app import mcp_client
from app.agents import chart_agent as C

REGIONS = [{"region": "N", "total": 1.0}, {"region": "S", "total": 2.0}]
MONTHS = [{"month": "2024-01", "total": 1.0}, {"month": "2024-02", "total": 5.0}, {"month": "2024-03", "total": 2.0}]


def test_chartable_needs_two_to_forty_rows_with_a_label_and_a_number():
    assert C.is_chartable(REGIONS) and C.is_chartable(MONTHS)
    assert not C.is_chartable([]) and not C.is_chartable(None)
    assert not C.is_chartable([{"a": "x", "n": 1}])                                  # one number is not a chart
    assert not C.is_chartable([{"a": "x"}, {"a": "y"}])                              # no numbers
    assert not C.is_chartable([{"n": 1}, {"n": 2}])                                  # no labels
    assert C.is_chartable([{"a": str(i), "n": i} for i in range(40)]) and not C.is_chartable([{"a": str(i), "n": i} for i in range(41)])


def test_dates_get_a_line_chart_and_categories_a_bar_chart():
    assert C.suggest_chart_kind(MONTHS) == "line" and C.suggest_chart_kind(REGIONS) == "bar"
    assert C.suggest_chart_kind([{"d": "2024-01-05", "n": 1}, {"d": "2024-01-06", "n": 2}]) == "line"
    assert C.suggest_chart_kind([{"d": "2024-01", "n": 1}, {"d": "North", "n": 2}]) == "bar"      # mixed labels: not a trend
    assert C.suggest_chart_kind([]) == "bar"


def test_make_chart_sends_the_right_axes_and_kind(monkeypatch):
    calls = []
    monkeypatch.setattr(mcp_client, "call_mcp_tool", lambda server, tool, args, dataset=None: calls.append((tool, args)) or {"error": None, "path": "/tmp/x.png"})
    out = C.make_chart(MONTHS, "Sales by month")
    assert out["path"] == "/tmp/x.png"
    tool, args = calls[0]
    assert tool == "generate_bar_chart" and (args["x_field"], args["y_field"], args["kind"], args["title"]) == ("month", "total", "line", "Sales by month")


def test_make_chart_refuses_unchartable_results_without_calling_the_tool(monkeypatch):
    monkeypatch.setattr(mcp_client, "call_mcp_tool", lambda *a, **k: (_ for _ in ()).throw(AssertionError("tool must not be called")))
    out = C.make_chart([{"n": 1}], "t")
    assert out["path"] is None and "chart" in out["error"]
