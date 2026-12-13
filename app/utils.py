import re


def mentioned_columns(text: str, columns: list[str], aliases: dict | None = None) -> list[str]:
    """Which known columns does `text` refer to?

    A column matches as a whole word by its own name, by its name with
    underscores turned into spaces ("years_experience" -> "years experience"),
    or by any alias from the dataset registry ("revenue" -> "sales").
    """
    text_l = (text or "").lower()
    aliases = aliases or {}
    found = []
    for col in columns:
        variants = {col.lower(), col.lower().replace("_", " ")}
        variants |= {a.lower() for a in aliases.get(col, [])}
        if any(re.search(rf"\b{re.escape(v)}\b", text_l) for v in variants):
            found.append(col)
    return found
