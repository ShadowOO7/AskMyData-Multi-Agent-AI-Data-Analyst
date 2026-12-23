"""Offline business definitions scoped to the sample dataset."""

import re

_SEED_TERMS = [
    {
        "id": "revenue",
        "text": "Revenue in this dataset is the 'sales' column — the gross transaction value recorded per order, before any discount is subtracted.",
    },
    {
        "id": "profit",
        "text": "Profit CANNOT be computed from this dataset. There is no cost-of-goods-sold or expense data — only gross sales (revenue) and discount are tracked. Any question about profit, margin, or net income should be answered as not computable, not estimated.",
    },
    {
        "id": "discount",
        "text": "Discount is stored as a decimal fraction (e.g. 0.05 means 5%), not a flat currency amount.",
    },
    {
        "id": "region",
        "text": "Region is one of exactly four fixed sales territories: North, South, East, West.",
    },
    {
        "id": "order",
        "text": "Each row in the sales table is a single order; order_id uniquely identifies it. There is no separate customer table — customer_id is just an identifier within this table.",
    },
]


def retrieve_business_context(question: str, k: int = 2) -> list[str]:
    words = set(re.findall(r"\w+", question.lower()))
    if words & {"margin", "income", "profits", "profitability"}:
        words.add("profit")
    if "orders" in words:
        words.add("order")
    if "regions" in words:
        words.add("region")
    if "sales" in words:
        words.add("revenue")
    return [
        t["text"]
        for t in sorted(_SEED_TERMS, key=lambda t: t["id"] != "profit")
        if t["id"] in words
    ][:k]
