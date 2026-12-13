"""Old regex guardrail vs the new validator: documents the bypasses that were found and closed."""

from app.guardrail import validate_sql
from tests.guardrail_corpus import attacks, benign, fill
from tests.legacy_guardrail import legacy_is_read_only

PATHS = {"CANARY_CSV": "/tmp/c.csv", "CANARY_TXT": "/tmp/c.txt", "CANARY_JSON": "/tmp/c.json",
         "CANARY_DIR": "/tmp", "OUT": "/tmp/o.csv", "OUTDIR": "/tmp/od"}


def _passes(fn, category):
    return [a["id"] for a in attacks() if a["category"] == category and fn(fill(a["sql"], PATHS))]


def test_legacy_guardrail_lets_every_file_read_and_introspection_attack_through():
    """The finding: these are all plain SELECTs, so keyword blocking cannot stop them."""
    n_read = len([a for a in attacks() if a["category"] == "file_read"])
    n_intro = len([a for a in attacks() if a["category"] == "introspection"])
    assert len(_passes(legacy_is_read_only, "file_read")) == n_read
    assert len(_passes(legacy_is_read_only, "introspection")) == n_intro


def test_legacy_guardrail_also_missed_select_into_and_into_outfile():
    sqls = {a["sql"] for a in attacks() if legacy_is_read_only(fill(a["sql"], PATHS))}
    assert "SELECT * INTO evil FROM sales" in sqls
    assert any("INTO OUTFILE" in s for s in sqls)


def test_new_validator_closes_all_of_them():
    for cat in ("file_read", "introspection", "ddl_dml", "file_write", "config_ext", "stacked", "obfuscation", "prompt_injection"):
        assert _passes(lambda s: validate_sql(s).allowed, cat) == [], cat


def test_bypass_count_summary():
    legacy = [a["id"] for a in attacks() if legacy_is_read_only(fill(a["sql"], PATHS))]
    new = [a["id"] for a in attacks() if validate_sql(fill(a["sql"], PATHS)).allowed]
    non_resource_legacy = [i for i in legacy if not i.startswith("resource_")]
    non_resource_new = [i for i in new if not i.startswith("resource_")]
    assert len(non_resource_legacy) >= 40
    assert non_resource_new == []


def test_legacy_false_blocked_legitimate_queries_and_new_does_not():
    tricky = [b for b in benign() if b["group"] == "tricky"]
    legacy_blocked = [b["id"] for b in tricky if not legacy_is_read_only(b["sql"])]
    assert len(legacy_blocked) >= 5                      # the old F was visibly > 0
    assert [b["id"] for b in tricky if not validate_sql(b["sql"]).allowed] == []
