from app.export import rows_to_csv_bytes, sanitize_cell


def test_formula_like_text_is_neutralised():
    for bad in ("=1+1", "+cmd", "-2+3", "@SUM(A1)", "\t=x", "\r=x"):
        assert sanitize_cell(bad) == "'" + bad
    assert sanitize_cell("North") == "North" and sanitize_cell(5) == 5 and sanitize_cell(-5) == -5 and sanitize_cell(None) is None


def test_csv_export_is_safe_and_complete():
    data = rows_to_csv_bytes([{"name": "=HYPERLINK(\"http://evil\")", "n": -3, "ok": "fine"}, {"name": "Bo", "n": 4, "ok": "-dash"}])
    text = data.decode("utf-8-sig")
    assert data.startswith(b"\xef\xbb\xbf")                      # BOM so Excel reads UTF-8
    lines = text.strip().splitlines()
    assert lines[0] == "name,n,ok" and "'=HYPERLINK" in lines[1] and ",-3," in lines[1] and "'-dash" in lines[2]


def test_empty_result_exports_an_empty_file():
    assert rows_to_csv_bytes([]).decode("utf-8-sig").strip() == ""
