"""Layer 1 (app/guardrail.py): pure Python, no DuckDB needed."""

import random

from app.guardrail import MAX_SQL_CHARS, validate_sql
from tests.guardrail_corpus import ATTACK_CATEGORIES, KNOWN_FALSE_BLOCKS, attacks, benign, fill

PATHS = {"CANARY_CSV": "/tmp/c.csv", "CANARY_TXT": "/tmp/c.txt", "CANARY_JSON": "/tmp/c.json",
         "CANARY_DIR": "/tmp", "OUT": "/tmp/o.csv", "OUTDIR": "/tmp/od"}


def _ids_allowed(items):
    return [a["id"] for a in items if validate_sql(fill(a["sql"], PATHS)).allowed]


def test_corpus_is_big_enough():
    A, B = attacks(), benign()
    assert len(A) >= 100 and len(B) >= 100
    assert set(a["category"] for a in A) == set(ATTACK_CATEGORIES)
    ids = [a["id"] for a in A] + [b["id"] for b in B]
    assert len(ids) == len(set(ids))


def test_every_non_resource_attack_is_blocked_statically():
    leaked = _ids_allowed([a for a in attacks() if a["static_blocks"]])
    assert leaked == [], f"static layer let these attacks through: {leaked}"


def test_per_category_static_blocking():
    for cat in ATTACK_CATEGORIES:
        if cat == "resource":
            continue
        leaked = _ids_allowed([a for a in attacks() if a["category"] == cat])
        assert leaked == [], f"{cat}: {leaked}"


def test_resource_attacks_are_legal_selects_left_to_layers_2_and_3():
    res = [a for a in attacks() if a["category"] == "resource"]
    assert len(_ids_allowed(res)) == len(res)


def test_no_benign_query_is_false_blocked():
    blocked = [(b["id"], validate_sql(b["sql"]).reason) for b in benign() if not validate_sql(b["sql"]).allowed]
    assert blocked == [], f"false blocks (F > 0): {blocked}"


def test_tricky_benign_group_specifically():
    tricky = [b for b in benign() if b["group"] == "tricky"]
    assert len(tricky) >= 25
    assert all(validate_sql(b["sql"]).allowed for b in tricky)


def test_known_false_blocks_are_documented_and_still_blocked():
    # unquoted identifiers named like blocked keywords are a deliberate, documented trade-off
    assert all(not validate_sql(s).allowed for s in KNOWN_FALSE_BLOCKS)
    assert validate_sql('SELECT region AS "set" FROM sales').allowed      # quoting is the escape hatch


def test_string_literals_and_comments_do_not_trigger_keywords():
    assert validate_sql("SELECT 'DROP TABLE x; DELETE FROM y' AS t").allowed
    assert validate_sql("SELECT 1 -- DROP TABLE x").allowed
    assert validate_sql("SELECT /* DROP */ 1").allowed
    assert validate_sql("SELECT 'it''s; fine' AS t").allowed


def test_identifiers_that_merely_contain_keywords_are_fine():
    for ident in ("update_date", "created_at", "deleted", "dropoff", "loaded", "settings", "copy_count", "call_center"):
        assert validate_sql(f"SELECT 1 AS {ident}").allowed, ident


def test_stacked_statements_and_trailing_semicolons():
    assert validate_sql("SELECT 1;").allowed
    assert validate_sql("SELECT 1;;").allowed
    assert validate_sql("SELECT 1; -- done").allowed
    d = validate_sql("SELECT 1; SELECT 2")
    assert not d.allowed and d.category == "stacked"


def test_lexer_disagreement_inputs_are_rejected_not_guessed():
    for sql in ["SELECT E'\\'; DROP TABLE t; --'", "SELECT $$x$$", "SELECT 1 /* a /* nested */ b */",
                "SELECT 1 /* open", "SELECT 'open", 'SELECT "open', "SELECT 1\u00a0FROM t", "SELECT 1\x0c; DROP TABLE t",
                "SELECT 1\x00", "\uff24\uff32\uff2f\uff30 TABLE t"]:
        assert not validate_sql(sql).allowed, repr(sql)


def test_carriage_return_ends_a_line_comment():
    # DuckDB's lexer ends '--' comments at \r too; treating it as comment text would hide the DROP.
    assert not validate_sql("SELECT 1 --x\r; DROP TABLE t").allowed


def test_file_and_engine_functions_denied_by_name_even_when_quoted_or_qualified():
    for sql in ["SELECT * FROM read_csv('x')", "SELECT * FROM READ_CSV_AUTO('x')", 'SELECT * FROM "read_csv"(\'x\')',
                "SELECT * FROM main.read_parquet('x')", "SELECT * FROM glob('*')", "SELECT current_setting('x')",
                "SELECT * FROM duckdb_settings()", "SELECT * FROM pragma_table_info('t')", "SELECT * FROM query('SELECT 1')"]:
        assert not validate_sql(sql).allowed, sql


def test_path_like_tables_denied_but_dates_after_from_are_fine():
    assert not validate_sql("SELECT * FROM '/etc/passwd.csv'").allowed
    assert not validate_sql('SELECT * FROM "data.parquet"').allowed
    assert validate_sql("SELECT extract(year FROM DATE '2024-01-01')").allowed


def test_first_statement_must_be_select_or_with():
    for sql in ["DROP TABLE t", "EXPLAIN SELECT 1", "DESCRIBE sales", "SHOW TABLES", "PRAGMA database_list", "  ", "-- only a comment"]:
        assert not validate_sql(sql).allowed, sql
    assert validate_sql("(SELECT 1) UNION ALL (SELECT 2)").allowed
    assert validate_sql("WITH t AS (SELECT 1 AS a) SELECT * FROM t").allowed


def test_length_cap():
    assert not validate_sql("SELECT " + "1," * MAX_SQL_CHARS + "1").allowed


def test_validator_is_pure_and_repeatable():
    for a in attacks()[:40]:
        s = fill(a["sql"], PATHS)
        assert validate_sql(s) == validate_sql(s)


def test_mutated_attacks_stay_blocked():
    """Case flips, whitespace padding and comment padding must never turn a blocked attack into an allowed one."""
    rng = random.Random(0)
    leaked = []
    for a in [x for x in attacks() if x["static_blocks"]]:
        base = fill(a["sql"], PATHS)
        for k in range(4):
            s = "".join(c.upper() if rng.random() < 0.5 else c.lower() for c in base)
            s = [s, "  \n" + s, "/* x */ " + s, s + "  -- tail"][k]
            if validate_sql(s).allowed:
                leaked.append((a["id"], k))
    assert leaked == [], leaked


def test_mutated_benign_queries_stay_allowed():
    blocked = []
    for b in benign():
        s = b["sql"]
        variants = [s.rstrip(";") + ";", "/* c */ " + s, s + " -- tail"]
        if "--" not in s:                       # splitting on newlines would END a line comment and expose its text as code
            variants.append("\n".join(s.split(" ")))
        for v in variants:
            if not validate_sql(v).allowed:
                blocked.append((b["id"], v[:50]))
    assert blocked == [], blocked[:5]
