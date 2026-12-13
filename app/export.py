"""Download helper: result rows to CSV, safe to open in Excel or Sheets.

Spreadsheet programs treat a cell that starts with = + - @ (or a tab / carriage return) as a formula, which lets
data from an untrusted file run commands on the person who opens the export (CSV injection). Such text cells
get a leading apostrophe. Real numbers are left alone.
"""

import pandas as pd

_DANGEROUS_START = ("=", "+", "-", "@", "\t", "\r")


def sanitize_cell(value):
    if isinstance(value, str) and value.startswith(_DANGEROUS_START):
        return "'" + value
    return value


def rows_to_csv_bytes(rows) -> bytes:
    df = pd.DataFrame(rows or [])
    for col in df.columns:
        if df[col].dtype == object or pd.api.types.is_string_dtype(df[col].dtype):
            df[col] = df[col].map(sanitize_cell)
    return df.to_csv(index=False).encode("utf-8-sig")
