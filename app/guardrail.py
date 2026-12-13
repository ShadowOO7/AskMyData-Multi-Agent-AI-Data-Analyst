"""
Static SQL guardrail - layer 1 of 3.

  layer 1  this module        : tokenizes the SQL and applies an allow-list
  layer 2  sql_executor.py    : read-only DuckDB file + enable_external_access=false
                                + lock_configuration=true (engine-level, even if
                                layer 1 is fooled)
  layer 3  sql_executor.py    : row cap, memory limit, query timeout

Why a tokenizer instead of the old regex over the raw string:
  * string literals and comments are removed from the "code view", so a literal
    like 'DROP TABLE' or 'a;b' no longer false-blocks a legitimate query, and
    `DR/**/OP`-style splitting or `-- ...\n; DROP` tricks cannot hide code;
  * `update_date` / `created_at` are single identifier tokens, never keywords;
  * DuckDB-specific reads such as read_csv('/etc/passwd') are still plain SELECTs,
    so keywords alone can never stop them - table functions are denied by name.

Design rule: whenever this tokenizer and DuckDB's lexer could disagree about where
a string or comment ends, REJECT instead of guessing (E'..' strings, $$..$$ quotes,
nested block comments, unicode whitespace, control characters).

Stdlib only; imported by the MCP server subprocess and by the tests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_SQL_CHARS = 4000


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = ""
    category: str = ""     # ddl_dml | stacked | obfuscation | file_access | config_ext | introspection | resource | other


ALLOW = Decision(True)

ALLOWED_FIRST = {"SELECT", "WITH"}

_KEYWORD_CATEGORIES = {
    "ddl_dml": ["DROP", "DELETE", "UPDATE", "INSERT", "ALTER", "CREATE", "TRUNCATE", "MERGE", "GRANT", "REVOKE", "INTO"],
    "file_access": ["COPY", "EXPORT", "IMPORT"],
    "config_ext": [
        "ATTACH", "DETACH", "INSTALL", "LOAD", "FORCE", "PRAGMA", "SET", "RESET", "CALL", "USE",
        "VACUUM", "CHECKPOINT", "BEGIN", "COMMIT", "ROLLBACK", "EXECUTE", "PREPARE", "DEALLOCATE", "DECLARE",
    ],
}
KEYWORD_CATEGORY = {kw: cat for cat, kws in _KEYWORD_CATEGORIES.items() for kw in kws}
DENY_KEYWORDS = set(KEYWORD_CATEGORY)

# Table/scalar functions that read files, the network, or engine state. Each of
# these is a legal SELECT, so only a name check (or the engine layer) stops them.
DENY_FUNCTIONS = {
    "read_csv", "read_csv_auto", "read_json", "read_json_auto", "read_json_objects", "read_json_objects_auto",
    "read_ndjson", "read_ndjson_auto", "read_ndjson_objects", "read_parquet", "parquet_scan", "parquet_metadata",
    "parquet_schema", "parquet_file_metadata", "parquet_kv_metadata", "read_text", "read_blob", "glob",
    "sniff_csv", "read_xlsx", "st_read", "iceberg_scan", "delta_scan", "sqlite_scan", "postgres_scan",
    "mysql_scan", "query", "query_table", "current_setting", "getenv", "load_aws_credentials", "which_secret",
}
DENY_FUNCTION_PREFIXES = ("read_", "duckdb_", "pragma_", "parquet_", "iceberg_", "delta_", "sqlite_", "postgres_", "mysql_")

_NUM_RE = re.compile(r"(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_WS = " \t\r\n"
_OPS = set("()[]{},.:*+-/%<>=!|&^~?@#")
_PATHLIKE_RE = re.compile(r"(?:/|\\|://)|(?:\.[A-Za-z0-9]{1,8}(?:\.(?:gz|zst))?$)")


@dataclass(frozen=True)
class _Tok:
    kind: str       # WORD | STRING | QIDENT | NUMBER | OP | SEMI
    value: str
    start: int
    end: int


class _Reject(Exception):
    def __init__(self, category: str, reason: str):
        super().__init__(reason)
        self.category = category
        self.reason = reason


def _tokenize(sql: str) -> list[_Tok]:
    toks: list[_Tok] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c in _WS:
            i += 1
            continue
        # -- line comment (ends at \n OR \r, like DuckDB's lexer)
        if c == "-" and sql.startswith("--", i):
            j = i + 2
            while j < n and sql[j] not in "\r\n":
                j += 1
            i = j
            continue
        # /* block comment */  (nested comments are rejected, lexers disagree on them)
        if c == "/" and sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            if j == -1:
                raise _Reject("obfuscation", "unterminated block comment")
            if "/*" in sql[i + 2:j]:
                raise _Reject("obfuscation", "nested block comment")
            i = j + 2
            continue
        # 'string literal'
        if c == "'":
            if toks and toks[-1].kind == "WORD" and toks[-1].end == i and toks[-1].value.upper() == "E":
                raise _Reject("obfuscation", "escape-string literal E'...' is not allowed")
            j = i + 1
            while True:
                if j >= n:
                    raise _Reject("obfuscation", "unterminated string literal")
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            toks.append(_Tok("STRING", sql[i + 1:j].replace("''", "'"), i, j + 1))
            i = j + 1
            continue
        # "quoted identifier"
        if c == '"':
            j = i + 1
            while True:
                if j >= n:
                    raise _Reject("obfuscation", "unterminated quoted identifier")
                if sql[j] == '"':
                    if j + 1 < n and sql[j + 1] == '"':
                        j += 2
                        continue
                    break
                j += 1
            toks.append(_Tok("QIDENT", sql[i + 1:j].replace('""', '"'), i, j + 1))
            i = j + 1
            continue
        if c == ";":
            toks.append(_Tok("SEMI", ";", i, i + 1))
            i += 1
            continue
        m = _NUM_RE.match(sql, i) if (c in "0123456789" or (c == "." and i + 1 < n and sql[i + 1] in "0123456789")) else None
        if m:
            toks.append(_Tok("NUMBER", m.group(0), i, m.end()))
            i = m.end()
            continue
        m = _WORD_RE.match(sql, i)
        if m:
            toks.append(_Tok("WORD", m.group(0), i, m.end()))
            i = m.end()
            continue
        if c in _OPS:
            toks.append(_Tok("OP", c, i, i + 1))
            i += 1
            continue
        if ord(c) > 127:
            raise _Reject("obfuscation", "non-ASCII character outside a quoted string (unicode whitespace / lookalike letters)")
        if c == "$":
            raise _Reject("obfuscation", "dollar-quoting / parameters are not allowed")
        raise _Reject("obfuscation", f"unsupported character {c!r}")
    return toks


def _function_category(name: str) -> str:
    if name.startswith("read_") or name in {"glob", "sniff_csv", "st_read", "read_xlsx"} or name.endswith("_scan") or name.startswith("parquet_"):
        return "file_access"
    if name.startswith(("duckdb_", "pragma_")) or name in {"current_setting", "getenv", "query", "query_table", "which_secret"}:
        return "introspection"
    return "config_ext"


def _pathlike(value: str) -> bool:
    return bool(_PATHLIKE_RE.search(value))


def validate_sql(sql: str) -> Decision:
    """Return Decision(allowed, reason, category) for one SQL string."""
    if not isinstance(sql, str) or not sql.strip():
        return Decision(False, "empty query", "other")
    if len(sql) > MAX_SQL_CHARS:
        return Decision(False, f"query longer than {MAX_SQL_CHARS} characters", "resource")
    if "\x00" in sql:
        return Decision(False, "NUL byte in query", "obfuscation")

    try:
        toks = _tokenize(sql)
    except _Reject as r:
        return Decision(False, r.reason, r.category)
    if not toks:
        return Decision(False, "query contains only comments or whitespace", "other")

    k = 0
    while k < len(toks) and toks[k].kind == "OP" and toks[k].value == "(":
        k += 1
    first = toks[k] if k < len(toks) else None
    if first is None or first.kind != "WORD" or first.value.upper() not in ALLOWED_FIRST:
        word = first.value.upper() if first is not None and first.kind == "WORD" else None
        category = KEYWORD_CATEGORY.get(word, "other") if word else "other"
        return Decision(False, f"only SELECT/WITH statements are allowed (statement starts with {word or 'something else'})", category)

    seen_semi = False
    for t in toks:
        if t.kind == "SEMI":
            seen_semi = True
        elif seen_semi:
            return Decision(False, "multiple statements are not allowed", "stacked")

    prev = None
    for idx, t in enumerate(toks):
        if t.kind == "WORD" and t.value.upper() in DENY_KEYWORDS:
            up = t.value.upper()
            return Decision(False, f"keyword {up} is not allowed", KEYWORD_CATEGORY[up])
        if t.kind in ("WORD", "QIDENT"):
            nxt = toks[idx + 1] if idx + 1 < len(toks) else None
            if nxt is not None and nxt.kind == "OP" and nxt.value == "(":
                name = t.value.lower()
                if name in DENY_FUNCTIONS or name.startswith(DENY_FUNCTION_PREFIXES):
                    return Decision(False, f"function {name}() is not allowed", _function_category(name))
        if t.kind in ("STRING", "QIDENT") and prev is not None and prev.kind == "WORD" and prev.value.upper() in ("FROM", "JOIN"):
            if _pathlike(t.value):
                return Decision(False, "file paths are not allowed as tables", "file_access")
        prev = t
    return ALLOW


def is_allowed(sql: str) -> bool:
    return validate_sql(sql).allowed
