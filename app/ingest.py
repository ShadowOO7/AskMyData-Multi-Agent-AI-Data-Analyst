"""
Safe ingestion of user-uploaded CSV / Excel files.

An upload is untrusted input, so it is never queried as-is. It is read with hard limits, cleaned
and re-written as a plain CSV in a private temp folder, and registered as a read-only dataset that
the normal pipeline (planner, SQL Agent, validator, guardrail, read-only DuckDB) then uses.

What the cleaning does, and why
  * size / row / column limits           : a public site must not be killable by one big file
  * column names -> ASCII snake_case     : the static SQL guardrail rejects unquoted odd characters, and
                                           reserved words (order, group, select...) would break generated SQL
  * ISO-looking text dates -> real dates : so date filters and GROUP BY month work; ambiguous 12/03/2024
                                           style dates are deliberately left as text
  * numbers stored as text -> numbers    : common in Excel exports; never when it would drop leading zeros
                                           (zip codes, ids). CSV files are read as text first for this reason
  * very long cells are cut              : limits prompt stuffing and memory use
  * a short "data hints" note            : distinct values of small categorical columns, ranges of numeric and
                                           date columns, so the SQL Agent writes correct filters

The file is never modified in place and never written back; the engine opens it read-only.
Uploads expire (default 1 hour) and are deleted when replaced.
"""

from __future__ import annotations

import csv
import io
import os
import re
import shutil
import tempfile
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from app.datasets import UPLOADS, DatasetSpec, register_upload, unregister_upload
from app.guardrail import DENY_KEYWORDS

MAX_UPLOAD_MB = float(os.environ.get("DATAPILOT_MAX_UPLOAD_MB", "20"))
MAX_ROWS = int(os.environ.get("DATAPILOT_MAX_UPLOAD_ROWS", "200000"))
MAX_COLS = int(os.environ.get("DATAPILOT_MAX_UPLOAD_COLS", "100"))
MAX_CELL_CHARS = 2000
UPLOAD_TTL_S = float(os.environ.get("DATAPILOT_UPLOAD_TTL_S", "3600"))
TABLE_NAME = "data"
TEXT_EXT = {".csv", ".tsv", ".txt"}
EXCEL_EXT = {".xlsx", ".xlsm"}
ALLOWED_EXT = TEXT_EXT | EXCEL_EXT

_RESERVED = {
    "select", "from", "where", "group", "order", "by", "limit", "offset", "table", "join", "on", "as", "and", "or", "not",
    "null", "case", "when", "then", "else", "end", "union", "all", "distinct", "having", "with", "in", "is", "like", "between",
    "exists", "true", "false", "user", "default", "primary", "check", "column", "constraint", "references", "foreign",
    "unique", "any", "some", "asc", "desc", "window", "left", "right", "inner", "outer", "full", "cross", "natural", "using", "values",
} | {k.lower() for k in DENY_KEYWORDS}

_ISO_DATE_RE = re.compile(r"^\s*\d{4}-\d{1,2}-\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)?\s*$")
_SYMBOL_NUMBER_RE = re.compile(r"^\s*[$\u20ac\u00a3]?\s*-?[\d,]+(\.\d+)?\s*%?\s*$")


class IngestError(ValueError):
    """Message is written for the person who uploaded the file."""


@dataclass
class IngestResult:
    spec: DatasetSpec
    rows: int
    columns: list = field(default_factory=list)       # [{"name", "kind"}]
    renamed: dict = field(default_factory=dict)       # original -> cleaned (only those that changed)
    warnings: list = field(default_factory=list)
    sheet: str | None = None
    filename: str = ""


# ------------------------------------------------------------------ reading
def _ext(filename: str) -> str:
    return Path(filename or "").suffix.lower()


def list_sheets(data: bytes, filename: str) -> list[str]:
    if _ext(filename) not in EXCEL_EXT:
        return []
    try:
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        names = list(wb.sheetnames)
        wb.close()
        return names
    except Exception as e:
        raise IngestError(f"Could not open this Excel file ({type(e).__name__}). Re-save it as .xlsx and try again.") from None


def read_table(data: bytes, filename: str, sheet: str | None = None) -> pd.DataFrame:
    ext = _ext(filename)
    if ext == ".xls":
        raise IngestError("Old .xls files are not supported. Open it in Excel and save as .xlsx or .csv.")
    if ext not in ALLOWED_EXT:
        raise IngestError(f"Unsupported file type {ext or '(none)'}. Upload a .csv, .tsv, .xlsx or .xlsm file.")
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024:
        raise IngestError(f"This file is {len(data) / 1024 / 1024:.1f} MB. The limit is {MAX_UPLOAD_MB:g} MB; remove columns or rows and try again.")
    if not data:
        raise IngestError("This file is empty.")
    try:
        if ext in EXCEL_EXT:
            df = pd.read_excel(io.BytesIO(data), sheet_name=sheet if sheet is not None else 0, engine="openpyxl", nrows=MAX_ROWS + 1)
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("latin-1")
            try:
                delim = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
            except csv.Error:
                delim = "\t" if ext == ".tsv" else ","
            df = pd.read_csv(io.StringIO(text), sep=delim, nrows=MAX_ROWS + 1, dtype=str)   # text first: types decided below, guarded
    except IngestError:
        raise
    except Exception as e:
        raise IngestError(f"Could not read this file ({type(e).__name__}). Check that it is a table with a header row.") from None
    return df


# ------------------------------------------------------------------ cleaning
def clean_column_names(columns) -> tuple[list[str], dict]:
    """ASCII snake_case, unique, never an SQL reserved word. Returns (new_names, {original: new} for changed ones)."""
    used: set[str] = set()
    names, renamed = [], {}
    for original in columns:
        s = unicodedata.normalize("NFKD", str(original)).encode("ascii", "ignore").decode()
        s = re.sub(r"[^0-9a-zA-Z]+", "_", s).strip("_").lower() or "unnamed"
        if s[0].isdigit():
            s = "col_" + s
        if s in _RESERVED:
            s += "_col"
        s = s[:60]
        base, i = s, 2
        while s in used:
            s = f"{base}_{i}"
            i += 1
        used.add(s)
        names.append(s)
        if s != str(original).lower():                 # a pure case change is not worth mentioning
            renamed[str(original)] = s
    return names, renamed


def _texty(series: pd.Series) -> bool:
    """True for text columns in both pandas 2 (object) and pandas 3 (string) dtypes."""
    return series.dtype == object or pd.api.types.is_string_dtype(series.dtype)


def _coerce(df: pd.DataFrame, warnings: list) -> pd.DataFrame:
    for col in df.columns:
        if not _texty(df[col]):
            continue
        values = df[col].dropna().astype(str)
        if values.empty:
            continue
        n = len(values)
        sample = values.head(300).str.strip()
        if sample.str.match(_ISO_DATE_RE).mean() >= 0.9:                      # ISO dates only; 12/03/2024 is ambiguous
            parsed = pd.to_datetime(df[col], errors="coerce", format="ISO8601")   # accepts date-only and date-time mixed
            if parsed.notna().sum() >= 0.95 * n:
                df[col] = parsed
                continue
        if sample.str.lower().isin(["true", "false"]).all():
            df[col] = df[col].astype(str).str.strip().str.lower().map({"true": True, "false": False})
            continue
        numeric = pd.to_numeric(df[col].astype(str).str.strip().where(df[col].notna()), errors="coerce")
        keeps_zero = values.str.match(r"^0\d+$").any()                         # zip codes, ids: never drop leading zeros
        if not keeps_zero and numeric.notna().sum() >= 0.95 * n:
            df[col] = numeric
        elif values.head(300).str.match(_SYMBOL_NUMBER_RE).mean() >= 0.5 and not keeps_zero:
            warnings.append(f'Column "{col}" looks like numbers with commas or symbols, so it is treated as text. '
                            "Remove the symbols in your file if you want to calculate with it.")
    long_cells = 0
    for col in df.columns:
        if _texty(df[col]):
            as_str = df[col].astype("string")
            long_cells += int((as_str.str.len() > MAX_CELL_CHARS).fillna(False).sum())
            df[col] = as_str.str.slice(0, MAX_CELL_CHARS).astype(object).where(df[col].notna(), None)
    if long_cells:
        warnings.append(f"{long_cells} cell(s) longer than {MAX_CELL_CHARS} characters were shortened.")
    return df


def _kind(dtype) -> str:
    if pd.api.types.is_bool_dtype(dtype):
        return "true/false"
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return "date"
    if pd.api.types.is_numeric_dtype(dtype):
        return "number"
    return "text"


def _safe_text(v, n=40) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(v)).strip()[:n]


def build_data_hints(df: pd.DataFrame, max_cat: int = 12, max_chars: int = 3000) -> str:
    lines = []
    for col in df.columns[:MAX_COLS]:
        s = df[col].dropna()
        if s.empty:
            continue
        kind = _kind(df[col].dtype)
        if kind == "text":
            uniq = s.astype(str).unique()
            if len(uniq) <= max_cat:
                lines.append(f"- {col}: " + ", ".join(_safe_text(u, 30) for u in sorted(uniq)))
        elif kind in ("number", "date"):
            lines.append(f"- {col}: from {_safe_text(s.min(), 25)} to {_safe_text(s.max(), 25)}")
    return "\n".join(lines)[:max_chars]


def _write_dates_as_text(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            has_time = (out[col].dropna() != out[col].dropna().dt.normalize()).any()
            out[col] = out[col].dt.strftime("%Y-%m-%d %H:%M:%S" if has_time else "%Y-%m-%d")
    return out


# ------------------------------------------------------------------ public API
def _root() -> str | None:
    return os.environ.get("DATAPILOT_UPLOAD_DIR") or None


def ingest_upload(data: bytes, filename: str, sheet: str | None = None) -> IngestResult:
    purge_expired()
    df = read_table(data, filename, sheet)
    df = df.dropna(how="all").dropna(axis=1, how="all")
    if df.empty or df.shape[1] == 0:
        raise IngestError("No data found. The first row should hold column names, with values below it.")
    if len(df) > MAX_ROWS:
        raise IngestError(f"This table has more than {MAX_ROWS:,} rows. Filter it down or split it, then upload again.")
    if df.shape[1] > MAX_COLS:
        raise IngestError(f"This table has {df.shape[1]} columns. The limit is {MAX_COLS}; remove the ones you do not need.")
    warnings: list[str] = []
    new_cols, renamed = clean_column_names(df.columns)
    df = df.copy()
    df.columns = new_cols
    df = _coerce(df, warnings)
    if renamed:
        warnings.append(f"{len(renamed)} column name(s) were simplified so they work in queries.")
    hints = build_data_hints(df)
    folder = Path(tempfile.mkdtemp(prefix="datapilot_up_", dir=_root()))
    csv_path = folder / "data.csv"
    _write_dates_as_text(df).to_csv(csv_path, index=False)
    name = "up_" + uuid.uuid4().hex[:10]
    safe_name = re.sub(r"[^A-Za-z0-9 ._-]+", "", Path(filename).name)[:80] or "uploaded file"
    spec = DatasetSpec(name=name, filename="data.csv", table=TABLE_NAME, description=f"Uploaded file: {safe_name}",
                       date_columns=tuple(c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])),
                       abs_path=str(csv_path), data_hints=hints, created_at=time.time())
    register_upload(spec)
    return IngestResult(spec=spec, rows=len(df), columns=[{"name": c, "kind": _kind(df[c].dtype)} for c in df.columns],
                        renamed=renamed, warnings=warnings, sheet=sheet, filename=safe_name)


def cleanup_upload(name: str) -> None:
    spec = unregister_upload(name)
    if spec is not None and spec.abs_path:
        shutil.rmtree(Path(spec.abs_path).parent, ignore_errors=True)
    try:
        from app import mcp_client
        mcp_client.forget_dataset(name)
    except Exception:
        pass


def purge_expired(now: float | None = None) -> int:
    now = time.time() if now is None else now
    stale = [n for n, sp in list(UPLOADS.items()) if sp.created_at and now - sp.created_at > UPLOAD_TTL_S]
    for n in stale:
        cleanup_upload(n)
    return len(stale)


def suggest_questions(result: IngestResult, limit: int = 4) -> list[str]:
    """Plain starter questions built from the file's own columns."""
    cols = result.columns
    nums = [c["name"] for c in cols if c["kind"] == "number"]
    cats = [c["name"] for c in cols if c["kind"] == "text"]
    pretty = lambda n: n.replace("_", " ")
    out = ["How many rows are in this table?"]
    if nums:
        out.append(f"What is the average {pretty(nums[0])}?")
    if nums and cats:
        out.append(f"Show total {pretty(nums[0])} by {pretty(cats[0])}.")
        out.append(f"Which {pretty(cats[0])} has the highest total {pretty(nums[0])}?")
    elif cats:
        out.append(f"How many rows are there for each {pretty(cats[0])}?")
    return out[:limit]
