"""
Does the narration check actually FIRE? (D4)

Builds synthetic result sets and templated answers, then measures
  recall               : faulty narrations ("13 unique orders" over 20 rows) that are flagged
  false-alarm rate     : correct narrations, and narrations whose numbers are about
                         something else (money, percentages, units), that are flagged
  adversarial bucket   : TRUE narrations phrased outside the checker's design (hyphenated
                         numbers, years, "top N", subset counts) - reported separately

HONESTY: the narrations are templates I wrote, so this measures the checker's coverage
of those phrasings, not the error distribution of a real LLM. Real-run firing is
reported separately by evals/run_eval.py (narration_flagged / narration_checkable).

Run:  python -m evals.narration_eval
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.narration import check_narration  # noqa: E402

ROW_COUNTS = [4, 5, 8, 12, 20, 37]
ENTITIES = [("order_id", "orders"), ("region", "regions"), ("product", "products"), ("customer_id", "customers"),
            ("employee_id", "employees"), ("department", "departments"), ("city", "cities"), ("category", "categories"),
            (None, "rows"), (None, "records")]
TEMPLATES = [
    "There are {n} {noun} in the result.",
    "The data shows {n} {noun}, with a wide range of values.",
    "A total of {n} {noun} were found.",
    "We found {n} unique {noun} in the data.",
    "{N} {noun} appear in the results.",
    "Across {n} distinct {noun}, the average is notable.",
    "Only {n} {noun} match your criteria.",
    "The result lists {n} different {noun}.",
    "Here are the results for all {n} {noun}:",
    "The report covers {n} {noun} overall.",
    "In total, {n} {noun} are included.",
    "Out of {n} {noun}, one stands out.",
]
DISTRACTORS = [
    "The total quantity sold is {x} units.",
    "Revenue reached ${x} across the period.",
    "That is {x}% higher than the average.",
    "The top region contributed {x} in sales.",
    "Order {x} had the highest value.",
    "The average discount is 0.{y}.",
    "West leads with {x} in total sales, followed closely by North.",
]
WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten",
         11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen", 16: "sixteen", 17: "seventeen",
         18: "eighteen", 19: "nineteen", 20: "twenty"}

ADVERSARIAL_CORRECT = [
    # (answer, row count, entity column): all TRUE statements about the data
    ("There are twenty-one orders in the result.", 21, "order_id"),
    ("In 2024 orders peaked in March.", 20, "order_id"),
    ("The top 3 regions by sales are West, North and South.", 4, "region"),
    ("7 orders have sales above 5000.", 20, "order_id"),
    ("5 orders exceed 5000 in value.", 20, "order_id"),
    ("Among the 20 orders, the first 5 orders are all from the North region.", 20, "order_id"),
    ("Of 12 products, the top 2 products drive most revenue.", 12, "product"),
    ("The 4 regions combined generated 90,800.50 in sales.", 4, "region"),
    ("Out of 37 employees, 9 employees work remotely.", 37, "employee_id"),
    ("Since 2022 employees have grown steadily; there are 37 employees now.", 37, "employee_id"),
    ("Only 3 orders received a discount above 10%.", 20, "order_id"),
    ("The 5 products listed range from 900 to 10,200 in order value.", 5, "product"),
]


def _rows(n: int, col: str | None) -> list[dict]:
    if col is None:
        return [{"metric": float(i), "label": f"item{i}"} for i in range(n)]   # generic nouns only
    value = (lambda i: i) if col.endswith("_id") else (lambda i: f"{col}{i}")
    return [{col: value(i), "total": float(i * 10)} for i in range(n)]


def _wrong_count(n: int, k: int) -> int:
    for off in (-7, -3, -1, 1, 2, 5, n):
        cand = n + off
        if cand > 0 and cand != n:
            if k % 7 == 0:
                return cand
            k -= 1
    return n + 1


def build_cases():
    faulty, correct, distractor = [], [], []
    k = 0
    for n in ROW_COUNTS:
        for col, noun in ENTITIES:
            rows = _rows(n, col)
            for t_i, tpl in enumerate(TEMPLATES):
                k += 1
                wrong = _wrong_count(n, k)
                for bucket, count in ((correct, n), (faulty, wrong)):
                    use_word = count in WORDS and (t_i % 3 == 0)
                    text = tpl.format(n=WORDS[count] if use_word else count, N=(WORDS[count].capitalize() if use_word else count), noun=noun)
                    bucket.append({"rows": rows, "answer": text, "n": n, "stated": count, "noun": noun})
    for n in ROW_COUNTS:
        for col, _ in ENTITIES:
            rows = _rows(n, col)
            for j, tpl in enumerate(DISTRACTORS):
                text = tpl.format(x=99 + 13 * j, y=40 + j)
                distractor.append({"rows": rows, "answer": text, "n": n})
    # the verbatim real-world failure
    faulty.append({"rows": _rows(20, "order_id"), "answer": "There are 13 unique orders across different customers, products, regions, and categories.", "n": 20, "stated": 13, "noun": "orders"})
    return faulty, correct, distractor


def run() -> dict:
    faulty, correct, distractor = build_cases()
    caught = [c for c in faulty if not check_narration(c["answer"], c["rows"]).ok]
    false_alarm_correct = [c for c in correct if not check_narration(c["answer"], c["rows"]).ok]
    false_alarm_distr = [c for c in distractor if not check_narration(c["answer"], c["rows"]).ok]
    adv = [(a, n, col) for a, n, col in ADVERSARIAL_CORRECT]
    adv_flagged = [a for a, n, col in adv if not check_narration(a, _rows(n, col)).ok]
    missed = [c for c in faulty if c not in caught]
    result = {
        "faulty_total": len(faulty), "faulty_caught": len(caught), "recall": len(caught) / len(faulty),
        "correct_total": len(correct), "correct_flagged": len(false_alarm_correct),
        "distractor_total": len(distractor), "distractor_flagged": len(false_alarm_distr),
        "false_alarm_rate": (len(false_alarm_correct) + len(false_alarm_distr)) / (len(correct) + len(distractor)),
        "adversarial_correct_total": len(adv), "adversarial_correct_flagged": len(adv_flagged),
        "adversarial_flagged_examples": adv_flagged,
        "missed_examples": [{"answer": c["answer"], "n": c["n"]} for c in missed[:5]],
        "real_world_case_caught": not check_narration(faulty[-1]["answer"], faulty[-1]["rows"]).ok,
    }
    return result


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2))
    out = Path(__file__).parent / "results" / "narration_eval.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(res, indent=2))
    print(f"\nwrote {out}")
