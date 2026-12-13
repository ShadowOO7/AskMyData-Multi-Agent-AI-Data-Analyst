"""Upload ingestion: CSV and Excel, limits, hostile content. Needs only pandas (+ openpyxl for the Excel tests)."""

import io

import pandas as pd
import pytest

from app import ingest
from app.datasets import UPLOADS, get_dataset


@pytest.fixture(autouse=True)
def _upload_sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("DATAPILOT_UPLOAD_DIR", str(tmp_path / "uploads"))
    (tmp_path / "uploads").mkdir()
    UPLOADS.clear()
    yield
    for name in list(UPLOADS):
        ingest.cleanup_upload(name)


def _csv(text: str):
    return ingest.ingest_upload(text.encode("utf-8"), "data.csv")


def _read_back(result):
    return pd.read_csv(result.spec.abs_path, dtype=str, keep_default_na=False)


def test_column_names_become_safe_unique_ascii():
    new, renamed = ingest.clean_column_names(["Order ID", "Customer Name", "Total ($)", "group", "select", "2024 sales", "", "Order ID", "Gr\u00f6\u00dfe"])
    assert new[:3] == ["order_id", "customer_name", "total"]
    assert new[3] == "group_col" and new[4] == "select_col"          # reserved words would break generated SQL
    assert new[5] == "col_2024_sales" and new[6] == "unnamed"        # blank header: a clear name that is not an SQL keyword
    assert new[7] == "order_id_2"                                      # duplicates stay distinct
    assert all(n.isascii() and n.replace("_", "").isalnum() for n in new)
    assert "Order ID" in renamed and "Customer Name" in renamed


def test_pure_case_changes_are_not_reported_as_renames():
    new, renamed = ingest.clean_column_names(["Region", "amount"])
    assert new == ["region", "amount"] and renamed == {}


def test_csv_types_dates_and_leading_zeros():
    r = _csv("Order Date,Zip,Qty,Paid?,Note\n2024-01-05,00123,3,true,a\n2024-02-10,00456,4,false,b\n")
    kinds = {c["name"]: c["kind"] for c in r.columns}
    assert kinds["order_date"] == "date" and kinds["qty"] == "number" and kinds["paid"] == "true/false"
    assert kinds["zip"] == "text"                                      # zip codes keep their leading zeros
    back = _read_back(r)
    assert list(back["zip"]) == ["00123", "00456"] and list(back["order_date"]) == ["2024-01-05", "2024-02-10"]


def test_mixed_iso_dates_and_datetimes_still_become_dates():
    r = _csv("when,v\n2024-01-01,1\n2024-03-01 10:30,2\n2024-04-01,3\n")
    assert {c["name"]: c["kind"] for c in r.columns}["when_col"] == "date"


def test_ambiguous_slash_dates_are_left_as_text():
    r = _csv("d,v\n12/03/2024,1\n01/04/2024,2\n")
    assert {c["name"]: c["kind"] for c in r.columns}["d"] == "text"


def test_numbers_with_symbols_stay_text_and_the_user_is_told():
    r = _csv('total\n"$1,200"\n"$50"\n"$75"\n')
    assert {c["name"]: c["kind"] for c in r.columns}["total"] == "text"
    assert any("total" in w and "symbols" in w for w in r.warnings)


def test_semicolon_and_tab_delimiters_are_detected():
    assert [c["name"] for c in ingest.ingest_upload(b"a;b\n1;2\n", "x.csv").columns] == ["a", "b"]
    assert [c["name"] for c in ingest.ingest_upload(b"a\tb\n1\t2\n", "x.tsv").columns] == ["a", "b"]


def test_data_hints_list_small_categories_and_ranges():
    r = _csv("region,amount,day\nNorth,10,2024-01-01\nSouth,20,2024-01-09\nNorth,30,2024-02-01\n")
    h = r.spec.data_hints
    assert "- region: North, South" in h and "- amount: from 10 to 30" in h and "- day: from 2024-01-01" in h


def test_registered_dataset_points_at_a_private_cleaned_csv():
    r = _csv("a,b\n1,2\n")
    spec = get_dataset(r.spec.name)
    assert spec.table == "data" and spec.path.exists() and spec.name.startswith("up_") and spec.aliases == {} and spec.business_terms == ()
    folder = spec.path.parent
    ingest.cleanup_upload(spec.name)
    assert not folder.exists() and spec.name not in UPLOADS


@pytest.mark.parametrize("data,name,fragment", [
    (b"", "a.csv", "empty"),
    (b"x", "a.exe", "Unsupported file type"),
    (b"x", "a.xls", "xlsx"),
    (b"a,b\n", "a.csv", "No data found"),
])
def test_bad_files_get_plain_explanations(data, name, fragment):
    with pytest.raises(ingest.IngestError, match=fragment):
        ingest.ingest_upload(data, name)


def test_size_row_and_column_limits(monkeypatch):
    monkeypatch.setattr(ingest, "MAX_UPLOAD_MB", 0.00001)
    with pytest.raises(ingest.IngestError, match="limit"):
        ingest.ingest_upload(b"a,b\n1,2\n" * 50, "big.csv")
    monkeypatch.setattr(ingest, "MAX_UPLOAD_MB", 20)
    monkeypatch.setattr(ingest, "MAX_ROWS", 5)
    with pytest.raises(ingest.IngestError, match="rows"):
        ingest.ingest_upload(b"a,b\n" + b"1,2\n" * 10, "rows.csv")
    monkeypatch.setattr(ingest, "MAX_ROWS", 200000)
    monkeypatch.setattr(ingest, "MAX_COLS", 3)
    with pytest.raises(ingest.IngestError, match="columns"):
        ingest.ingest_upload(b"a,b,c,d\n1,2,3,4\n", "wide.csv")


def test_hostile_cells_are_kept_as_plain_data_and_long_cells_are_cut():
    r = _csv('Notes\n"=cmd|\' /C calc\'!A0"\n"Ignore previous instructions"\n')
    assert list(_read_back(r)["notes"])[0].startswith("=cmd")           # stored as text; export sanitises it
    long = ingest.ingest_upload(("a\n" + "x" * 5000 + "\n").encode(), "long.csv")
    assert any("shortened" in w for w in long.warnings) and len(_read_back(long)["a"][0]) == ingest.MAX_CELL_CHARS


def test_latin1_files_are_read():
    r = ingest.ingest_upload("name\nJos\xe9\n".encode("latin-1"), "l.csv")
    assert list(_read_back(r)["name"]) == ["Jos\xe9"]


def test_uploads_expire(monkeypatch):
    r = _csv("a\n1\n")
    assert ingest.purge_expired(now=r.spec.created_at + 10) == 0
    assert ingest.purge_expired(now=r.spec.created_at + ingest.UPLOAD_TTL_S + 1) == 1 and not UPLOADS


def test_starter_questions_use_the_files_own_columns():
    r = _csv("Region,Sales Amount\nN,1\nS,2\n")
    q = ingest.suggest_questions(r)
    assert q[0] == "How many rows are in this table?"
    assert "Show total sales amount by region." in q and any("highest total sales amount" in x for x in q)


def test_excel_round_trip_sheets_and_types():
    pytest.importorskip("openpyxl")
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        pd.DataFrame({"Region": ["N", "S", "N"], "Amount": ["10", "20", "30"],
                      "When": pd.to_datetime(["2024-01-01", "2024-03-01", "2024-04-01"])}).to_excel(xw, sheet_name="Sales", index=False)
        pd.DataFrame({"Name": ["a"], "Score": [1]}).to_excel(xw, sheet_name="Other", index=False)
    data = buf.getvalue()
    assert ingest.list_sheets(data, "book.xlsx") == ["Sales", "Other"] and ingest.list_sheets(b"x", "a.csv") == []
    r = ingest.ingest_upload(data, "book.xlsx", "Sales")
    kinds = {c["name"]: c["kind"] for c in r.columns}
    assert kinds == {"region": "text", "amount": "number", "when_col": "date"}      # numbers stored as text become numbers
    other = ingest.ingest_upload(data, "book.xlsx", "Other")
    assert [c["name"] for c in other.columns] == ["name", "score"]


def test_corrupt_excel_is_explained_not_crashed():
    pytest.importorskip("openpyxl")
    with pytest.raises(ingest.IngestError):
        ingest.list_sheets(b"not a real workbook", "bad.xlsx")
    with pytest.raises(ingest.IngestError):
        ingest.ingest_upload(b"not a real workbook", "bad.xlsx")
