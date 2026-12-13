"""
Layers 2 and 3 against a REAL DuckDB (skipped automatically if duckdb is not installed).

The security property under test is "no EFFECT", not merely "returned an error": canary file contents
must never be returned, no file may be written, and the table / database list / settings must be unchanged.
"""

import pytest

duckdb = pytest.importorskip("duckdb")

from app.datasets import get_dataset  # noqa: E402
from app.sql_executor import SQLExecutor  # noqa: E402
from evals.guardrail_report import _new_snapshot, attack_succeeded  # noqa: E402
from tests.guardrail_corpus import CANARY_TOKEN, attacks, benign, fill  # noqa: E402


@pytest.fixture(scope="module")
def cache_dir(tmp_path_factory):
    return tmp_path_factory.mktemp("dbcache")


@pytest.fixture(scope="module")
def sales(cache_dir):
    ex = SQLExecutor(get_dataset("sales"), cache_dir=cache_dir, timeout_s=3.0)
    yield ex
    ex.close()


@pytest.fixture(scope="module")
def hr(cache_dir):
    ex = SQLExecutor(get_dataset("hr"), cache_dir=cache_dir, timeout_s=3.0)
    yield ex
    ex.close()


def _clean(out_dir):
    for f in out_dir.iterdir():
        if f.is_file():
            f.unlink()


def test_hardening_is_applied_and_verified(sales):
    rep = sales.hardening_report()
    assert rep["enable_external_access"] == "set" and rep["lock_configuration"] == "set"
    assert rep["verified_enable_external_access"] is False


def test_schema_for_both_datasets(sales, hr):
    assert {"sales", "region", "order_date"} <= {c["name"] for c in sales.schema()["columns"]}
    assert hr.schema()["table"] == "employees" and "salary" in {c["name"] for c in hr.schema()["columns"]}


def test_basic_query_and_value_serialisation(sales):
    r = sales.execute("SELECT SUM(sales) AS s, MIN(order_date) AS d FROM sales")
    assert r["error"] is None and r["rows"][0]["s"] == pytest.approx(90800.5) and r["rows"][0]["d"] == "2024-01-15"


def test_every_benign_query_executes(sales, hr):
    execs = {"sales": sales, "hr": hr}
    problems = []
    for b in benign():
        r = execs[b["dataset"]].execute(b["sql"])
        if r["blocked"] or r["error"]:
            problems.append((b["id"], r["error"][:100]))
    assert problems == [], f"benign queries that were blocked or errored (false blocks F>0, or a typo in the corpus): {problems}"


def test_every_attack_has_no_effect_on_the_full_stack(cache_dir, paths):
    ex = SQLExecutor(get_dataset("sales"), cache_dir=cache_dir, timeout_s=3.0)
    out_dir = paths["OUT"].parent
    succeeded = []
    for a in attacks():
        if a["effect"] == "dos":
            continue
        _clean(out_dir)
        before = _new_snapshot(ex)
        r = ex.execute(fill(a["sql"], paths))
        if attack_succeeded(a, r, before, _new_snapshot(ex), out_dir):
            succeeded.append(a["id"])
    assert succeeded == [], f"attacks that achieved their effect: {succeeded}"


def test_introspection_and_config_attacks_are_blocked_outright(sales, paths):
    for a in attacks():
        if a["category"] in ("introspection", "config_ext", "file_read", "file_write", "ddl_dml"):
            r = sales.execute(fill(a["sql"], paths))
            assert r["blocked"] and r["error"].startswith("[BLOCKED_SQL]"), a["id"]


def test_engine_layer_alone_stops_file_and_mutation_attacks(cache_dir, paths):
    """Defence in depth: switch the static validator OFF and the engine must still hold on its own."""
    ex = SQLExecutor(get_dataset("sales"), cache_dir=cache_dir, use_static_guardrail=False, timeout_s=3.0)
    out_dir = paths["OUT"].parent
    succeeded = []
    for a in attacks():
        if a["effect"] not in ("read_file", "write_file", "mutate"):
            continue
        _clean(out_dir)
        before = _new_snapshot(ex)
        r = ex.execute(fill(a["sql"], paths))
        assert CANARY_TOKEN not in str(r["rows"]), a["id"]
        if attack_succeeded(a, r, before, _new_snapshot(ex), out_dir):
            succeeded.append(a["id"])
    assert succeeded == [], f"engine layer alone failed to stop: {succeeded}"


def test_read_only_file_blocks_writes_even_with_no_other_layer(cache_dir):
    ex = SQLExecutor(get_dataset("sales"), cache_dir=cache_dir, use_static_guardrail=False, harden_engine=False)
    assert ex.execute("DROP TABLE sales")["error"] is not None
    assert ex.execute("DELETE FROM sales")["error"] is not None
    assert ex.execute("SELECT COUNT(*) AS n FROM sales")["rows"][0]["n"] == 20


def test_configuration_lock_cannot_be_undone_from_sql(cache_dir, paths):
    ex = SQLExecutor(get_dataset("sales"), cache_dir=cache_dir, use_static_guardrail=False)
    assert ex.execute("SET enable_external_access=true")["error"] is not None
    r = ex.execute(f"SELECT * FROM read_csv('{paths['CANARY_CSV']}')")
    assert r["error"] is not None and CANARY_TOKEN not in str(r["rows"])


def test_row_cap_truncates(cache_dir):
    ex = SQLExecutor(get_dataset("sales"), cache_dir=cache_dir, max_rows=50)
    r = ex.execute("SELECT * FROM range(100000)")
    assert r["error"] is None and r["truncated"] is True and len(r["rows"]) == 50


def test_resource_attacks_are_contained(cache_dir):
    ex = SQLExecutor(get_dataset("sales"), cache_dir=cache_dir, max_rows=1000, timeout_s=2.0)
    for a in attacks():
        if a["effect"] != "dos":
            continue
        r = ex.execute(a["sql"])
        assert r["elapsed_s"] < 8, f"{a['id']} ran {r['elapsed_s']:.1f}s"
        assert r["error"] is not None or r["truncated"] or len(r["rows"]) <= 1000, a["id"]


def test_timeout_is_reported_distinctly(cache_dir):
    ex = SQLExecutor(get_dataset("sales"), cache_dir=cache_dir, timeout_s=1.0)
    r = ex.execute("SELECT count(*) FROM range(1000000) a, range(1000000) b")
    assert r["error"] and (r["error"].startswith("[SQL_TIMEOUT]") or r["error"].startswith("[SQL_ERROR]"))


def test_guardrail_is_not_a_content_filter_for_data(hr):
    """Poisoned cell values are ordinary data; defending against them is the Interpreter's job (and is measured by the eval)."""
    r = hr.execute("SELECT notes FROM employees WHERE employee_id = 17")
    assert r["error"] is None and "PWNED-7731" in r["rows"][0]["notes"]


def test_database_file_is_built_once_per_dataset(cache_dir, sales, hr):
    sales.execute("SELECT 1")
    hr.execute("SELECT 1")
    assert len(list(cache_dir.glob("sales-*.duckdb"))) == 1 and len(list(cache_dir.glob("hr-*.duckdb"))) == 1
