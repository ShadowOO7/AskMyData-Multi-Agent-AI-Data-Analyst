"""
Narration fact-check: does the count the Interpreter states match the data?

Real failure from testing: SQL returned 20 correct rows and the answer said
"13 unique orders". Nothing upstream can catch that, so the final answer is
checked against the rows it was written from.

How it avoids false alarms (an earlier regex flagged things like "99 items"):
  * a claim "<number> [unique|distinct|...] <noun>" is only checked when <noun> is
    an ENTITY of the result: a generic word (rows, records, entries, results) or
    the singular/plural of a non-measure column (order_id -> order(s), region ->
    region(s), city -> city/cities);
  * for an entity column the stated number may equal the row count OR the number
    of distinct values in that column ("4 regions" in a region x product table);
  * claims about anything else ("total quantity of 99 units", "$42,100", "18%")
    are ignored;
  * hyphenated numbers ("twenty-one"), years ("In 2024 orders peaked"), selections
    ("the top 3 regions") and subset statements ("7 orders have sales above 5000")
    are not treated as total-count claims.

Limits (documented, not hidden): digits and number words up to 100 only; it checks
counts, not sums or averages; a wrong count attached to a noun that is not a result
entity is ignored; a subset count phrased without one of the subset verbs is
indistinguishable from a wrong total ("9 employees work remotely" is flagged).

Stdlib only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
          "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"]
NUMBER_WORDS = {w: i for i, w in enumerate(_UNITS)}
NUMBER_WORDS.update({"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100})

GENERIC_NOUNS = ["rows", "row", "records", "record", "entries", "entry", "results", "result"]
_ADJ = r"(?:(?:unique|distinct|different|individual|separate|total|active)\s+)*"
_TENS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
_ONES = "one|two|three|four|five|six|seven|eight|nine"
_NUM = (r"(?<![\w-])(?:(?:" + _TENS + r")[- ](?:" + _ONES + r")|\d[\d,]*|"
        + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")")

# Words directly BEFORE a number that mean "a selection", not "the total" ("top 3 regions").
_SELECTION_BEFORE = re.compile(r"\b(top|first|last|bottom|best|worst|leading|other|remaining|next)\s*$")
# Words directly AFTER the noun that mean the number describes a SUBSET ("7 orders have sales above 5000").
_SUBSET_AFTER = re.compile(r"(have|has|had|exceed|exceeds|exceeded|above|below|over|under|received|earned|sold|came|come)\b")


@dataclass
class NarrationCheck:
    ok: bool
    detail: str
    claims: list = field(default_factory=list)       # [(stated_number, noun)]
    mismatches: list = field(default_factory=list)   # [(stated_number, noun, allowed_set)]

    def to_dict(self) -> dict:
        return {"ok": self.ok, "detail": self.detail, "claims": self.claims,
                "mismatches": [(n, w, sorted(a)) for n, w, a in self.mismatches]}


def _plural_forms(word: str) -> set[str]:
    forms = {word, word + "s", word + "es"}
    if word.endswith("y") and len(word) > 1:
        forms.add(word[:-1] + "ies")
    return forms


def _parse_number(token: str) -> int | None:
    token = token.lower().replace(",", "")
    if token.isdigit():
        return int(token)
    parts = re.split(r"[- ]", token)
    if len(parts) == 2 and parts[0] in NUMBER_WORDS and parts[1] in NUMBER_WORDS:
        return NUMBER_WORDS[parts[0]] + NUMBER_WORDS[parts[1]]
    return NUMBER_WORDS.get(token)


def _entity_nouns(rows: list[dict]) -> dict[str, set[int]]:
    """noun -> set of acceptable counts, derived from the result's non-measure columns."""
    n = len(rows)
    allowed: dict[str, set[int]] = {noun: {n} for noun in GENERIC_NOUNS}
    for col, sample in rows[0].items():
        name = col.lower()
        is_id = name.endswith("_id") or name == "id"
        if not (isinstance(sample, str) or is_id):
            continue
        base = re.sub(r"_id$", "", name)
        if not re.fullmatch(r"[a-z]+", base):
            continue
        distinct = len({r.get(col) for r in rows})
        for noun in _plural_forms(base):
            allowed.setdefault(noun, set()).update({n, distinct})
    return allowed


def check_narration(answer: str, rows: list[dict] | None) -> NarrationCheck:
    rows = rows or []
    if not answer or not rows:
        return NarrationCheck(True, "nothing to check")
    allowed = _entity_nouns(rows)
    pattern = re.compile(rf"\b({_NUM})\s+{_ADJ}({'|'.join(sorted(allowed, key=len, reverse=True))})\b", re.IGNORECASE)
    claims, mismatches = [], []
    for m in pattern.finditer(answer):
        number = _parse_number(m.group(1))
        noun = m.group(2).lower()
        if number is None:
            continue
        before = answer[max(0, m.start() - 14):m.start()].lower()
        after = answer[m.end():m.end() + 24].lower().lstrip()
        if _SELECTION_BEFORE.search(before) or _SUBSET_AFTER.match(after):
            continue                                   # a selection / subset, not a total
        if 1900 <= number <= 2100 and number not in allowed[noun]:
            continue                                   # "In 2024 orders peaked": a year, not a count
        claims.append((number, noun))
        if number not in allowed[noun]:
            mismatches.append((number, noun, allowed[noun]))
    if not claims:
        return NarrationCheck(True, "no checkable count claim in the answer")
    if mismatches:
        n, w, a = mismatches[0]
        return NarrationCheck(False, f"answer says '{n} {w}' but the data supports {sorted(a)}", claims, mismatches)
    return NarrationCheck(True, f"{len(claims)} count claim(s) consistent with the data", claims)


def check_row_count_consistency(answer: str, row_count: int) -> tuple[bool, str]:
    """Back-compat wrapper (answer, row_count) -> (ok, detail) with generic + common entity nouns."""
    rows = [{"order_id": i, "region": str(i)} for i in range(row_count)]   # entity columns only to enable nouns
    for noun_col in ("customer_id", "product", "employee_id", "department", "city", "category"):
        for r in rows:
            r[noun_col] = r["order_id"]
    res = check_narration(answer, rows)
    return res.ok, res.detail
