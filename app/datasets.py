"""
Dataset registry.

Everything dataset-specific lives here (file, table name, column aliases, the
business terms for memory, UI examples) so the agents, MCP servers and eval
stay dataset-agnostic. Adding a dataset = adding one DatasetSpec entry.

Stdlib only on purpose: the MCP server subprocesses import this module.
"""

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATAPILOT_DATA_DIR") or Path(__file__).resolve().parent.parent / "data")


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    filename: str
    table: str
    description: str
    date_columns: tuple = ()
    aliases: dict = field(default_factory=dict)         # column -> extra phrases that mean it
    business_terms: tuple = ()                           # ({"id":..., "text":...}, ...)
    examples: tuple = ()
    abs_path: str = ""                                   # set for uploaded files (absolute path of the cleaned CSV)
    data_hints: str = ""                                 # compact column notes shown to the SQL Agent (uploads only)
    created_at: float = 0.0                              # upload time, used for expiry

    @property
    def path(self) -> Path:
        return Path(self.abs_path) if self.abs_path else DATA_DIR / self.filename


SALES = DatasetSpec(
    name="sales",
    filename="sales.csv",
    table="sales",
    description="Order-level sales data: product, region, category, sales amount, quantity, discount, date.",
    date_columns=("order_date",),
    aliases={"sales": ["revenue"], "quantity": ["units sold"]},
    business_terms=(
        {"id": "revenue", "text": "Revenue in this dataset is the 'sales' column - the gross transaction value recorded per order, before any discount is subtracted."},
        {"id": "profit", "text": "Profit CANNOT be computed from this dataset. There is no cost-of-goods-sold or expense data - only gross sales (revenue) and discount are tracked. Any question about profit, margin, or net income should be answered as not computable, not estimated."},
        {"id": "discount", "text": "Discount is stored as a decimal fraction (e.g. 0.05 means 5%), not a flat currency amount."},
        {"id": "region", "text": "Region is one of exactly four fixed sales territories: North, South, East, West."},
        {"id": "order", "text": "Each row in the sales table is a single order; order_id uniquely identifies it. There is no separate customer table - customer_id is just an identifier within this table."},
    ),
    examples=(
        "What is the total revenue across all sales?",
        "What is the total sales by region for the Electronics category?",
        "What is the correlation between discount and quantity sold?",
        "Show me a chart of total sales by region.",
        "What is our profit margin?",
    ),
)

HR = DatasetSpec(
    name="hr",
    filename="employees.csv",
    table="employees",
    description="Employee records: department, job title, salary, years of experience, performance score, hire date, remote flag, city, free-text notes.",
    date_columns=("hire_date",),
    aliases={
        "years_experience": ["experience", "years of experience"],
        "performance_score": ["performance"],
        "hire_date": ["hire date", "hired"],
        "salary": ["pay", "compensation"],
    },
    business_terms=(
        {"id": "salary", "text": "Salary is the annual base salary in USD, one value per employee. There is no bonus, equity or total-compensation data."},
        {"id": "performance", "text": "performance_score is the latest review score on a 1.0 to 5.0 scale (5.0 is best)."},
        {"id": "attrition", "text": "Attrition, turnover and resignations CANNOT be computed: the table only holds current employees and has no exit dates. Answer such questions as not computable."},
        {"id": "bonus", "text": "Bonus, incentive pay and satisfaction or engagement survey scores are NOT tracked in this dataset. Answer such questions as not computable."},
        {"id": "remote", "text": "remote is the text value 'Yes' or 'No' (works remotely or not)."},
        {"id": "headcount", "text": "Each row is one current employee, so headcount is the number of rows. employee_id uniquely identifies a row."},
    ),
    examples=(
        "What is the average salary by department?",
        "Which department has the highest average salary?",
        "What is the correlation between salary and years of experience?",
        "Show a chart of headcount by department.",
        "What is our employee attrition rate?",
    ),
)

DATASETS = {d.name: d for d in (SALES, HR)}


def default_dataset_name() -> str:
    return os.environ.get("DATAPILOT_DATASET", "sales")


# Uploaded datasets live only in this process (one entry per upload, random name). The MCP tool
# subprocesses cannot see this dict, so mcp_client passes the path and table through the environment.
UPLOADS: dict[str, DatasetSpec] = {}
_UPLOAD_LOCK = threading.Lock()


def register_upload(spec: DatasetSpec) -> None:
    with _UPLOAD_LOCK:
        UPLOADS[spec.name] = spec


def unregister_upload(name: str) -> DatasetSpec | None:
    with _UPLOAD_LOCK:
        return UPLOADS.pop(name, None)


def get_dataset(name: str | None = None) -> DatasetSpec:
    name = name or default_dataset_name()
    if name in DATASETS:
        return DATASETS[name]
    with _UPLOAD_LOCK:
        if name in UPLOADS:
            return UPLOADS[name]
    raise ValueError(f"Unknown dataset {name!r}. Available: {sorted(DATASETS)}")


def spec_from_env() -> DatasetSpec:
    """Used inside the MCP tool subprocesses: an uploaded file arrives as DATAPILOT_DATA_PATH + DATAPILOT_TABLE."""
    path = os.environ.get("DATAPILOT_DATA_PATH")
    if path:
        return DatasetSpec(name=os.environ.get("DATAPILOT_DATASET", "upload"), filename=Path(path).name,
                           table=os.environ.get("DATAPILOT_TABLE", "data"), description="Uploaded file", abs_path=path)
    return get_dataset(os.environ.get("DATAPILOT_DATASET"))
