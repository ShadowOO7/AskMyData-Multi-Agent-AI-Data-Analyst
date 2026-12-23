"""Generate a closed set of verifiable facts from the complete result."""

from numbers import Real
from math import isfinite
from app.llm import get_llm


def describe(row):
    return ", ".join(f"{k} = {v}" for k, v in row.items())


def facts(rows):
    if len(rows) == 1:
        return [describe(rows[0])]
    items = [f"The result contains {len(rows)} rows."]
    for key in rows[0]:
        valid = [r for r in rows if r[key] is not None]
        if not valid or not all(
            isinstance(r[key], Real) and isfinite(r[key]) for r in valid
        ):
            continue
        for label, fn in (("Highest", max), ("Lowest", min)):
            row = fn(valid, key=lambda r: r[key])
            items.append(
                f"{label} {key} among returned rows (one matching row) — {describe(row)}"
            )
    if len(items) == 1:
        items.append("First row — " + describe(rows[0]))
    return items


def interpreter_node(state):
    if not state.get("validated"):
        return {
            "status": "rejected",
            "final_answer": state.get("validation_notes") or "No usable result.",
        }
    choices = facts(state["sql_result"])
    answer = choices[0]
    if len(choices) > 1 and not state.get("snapshot"):
        prompt = (
            f"Question: {state['raw_query']}\nChoose the most relevant fact below. Copy exactly one full line verbatim.\n"
            + "\n".join(choices[1:9])[:5000]
        )
        answer = get_llm().invoke(prompt).content.strip()
    return {"final_answer": answer, "status": "done"}


def fact_checker(state):
    if not state.get("validated"):
        return {"evidence": []}
    choices = facts(state["sql_result"])
    selected = state["final_answer"]
    matched = selected in choices and (len(choices) == 1 or selected != choices[0])
    if not matched and len(choices) > 1 and not state.get("snapshot"):
        selected = (
            get_llm()
            .invoke(
                f"Return exactly one of these lines for {state['raw_query']}, without commentary:\n"
                + "\n".join(choices[1:5])[:3000]
            )
            .content.strip()
        )
        matched = selected in choices and (len(choices) == 1 or selected != choices[0])
    evidence = [choices[0]]
    if len(choices) > 1:
        evidence.append(selected if matched and selected != choices[0] else choices[1])
    answer = "\n".join(evidence)
    if state.get("chart_path"):
        answer += f"\n\n[Chart saved to {state['chart_path']}]"
    if state.get("chart_error"):
        answer += "\nChart unavailable: " + state["chart_error"]
    return {
        "evidence": evidence,
        "final_answer": answer,
        "trace": state["trace"]
        + [
            dict(
                agent="fact_checker",
                action="match" if matched else "fallback",
                detail="Checked against returned rows",
            )
        ],
    }
