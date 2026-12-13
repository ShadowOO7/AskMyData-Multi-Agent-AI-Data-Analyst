"""
Exact copy of the ORIGINAL guardrail (the regex version that shipped in
sql_tool_server.py before the hardening work). Kept only so the test-suite and
evals/guardrail_report.py can measure what it let through, which is the
"found and closed N bypasses" number.
"""

import re

_BLOCKED_KEYWORDS = [
    "drop", "delete", "update", "insert", "alter", "create",
    "truncate", "attach", "copy", "pragma", "install", "load",
    "grant", "revoke", "call", "export", "import",
]


def legacy_is_read_only(sql: str) -> bool:
    stripped = sql.strip().rstrip(";").strip()
    lowered = stripped.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        return False
    if ";" in stripped:
        return False
    for kw in _BLOCKED_KEYWORDS:
        if re.search(rf"\b{kw}\b", lowered):
            return False
    return True
