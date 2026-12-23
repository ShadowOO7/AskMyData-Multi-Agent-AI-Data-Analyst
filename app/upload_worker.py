"""Parse one upload in a short-lived worker without application credentials."""

import json
from pathlib import Path

sys_path = str(Path(__file__).resolve().parents[1])
import sys
import zipfile
from io import BytesIO

sys.path.insert(0, sys_path)


def parse(data, suffix):
    if suffix in (".xlsx", ".xlsm"):
        import defusedxml.ElementTree

        if not data.startswith(b"PK\x03\x04"):
            raise ValueError("Invalid XLSX")
        with zipfile.ZipFile(BytesIO(data)) as z:
            files = z.infolist()
            if len(files) > 512 or sum(f.file_size for f in files) > 64_000_000:
                raise ValueError("Expanded workbook too large")
            if not {"xl/workbook.xml", "[Content_Types].xml"} <= set(z.namelist()):
                raise ValueError("Missing workbook")
            if any(
                f.flag_bits & 1 or f.filename.lower().endswith(".bin") for f in files
            ):
                raise ValueError("Unsupported workbook")
            for f in files:
                if f.filename.endswith((".xml", ".rels")):
                    with z.open(f) as stream:
                        for _, node in defusedxml.ElementTree.iterparse(
                            stream, forbid_dtd=True
                        ):
                            node.clear()
    elif suffix not in (".csv", ".tsv") or b"\0" in data:
        raise ValueError("Invalid text")
    from app.ingest import (
        read_table,
        list_sheets,
        clean_column_names,
        _coerce,
        MAX_ROWS,
        MAX_COLS,
    )

    if sys.argv[2] == "list":
        print(json.dumps(list_sheets(data, "sheet" + suffix)))
        sys.exit(0)
    df = (
        read_table(data, "input" + suffix, sys.argv[3] or None)
        .dropna(how="all")
        .dropna(axis=1, how="all")
        .reset_index(drop=True)
    )
    if (
        df.empty
        or len(df) > min(MAX_ROWS, 100000)
        or len(df.columns) > min(MAX_COLS, 200)
        or df.memory_usage(deep=True).sum() > 64000000
    ):
        raise ValueError("Invalid table size")
    df.columns = df.columns.map(str)
    if any(len(c) > 128 or not c.isprintable() for c in df):
        raise ValueError("Invalid headers")
    df.columns, renamed = clean_column_names(df.columns)
    warnings = []
    df = _coerce(df, warnings)
    print(json.dumps(dict(renamed=renamed, warnings=warnings)), flush=True)
    return df


if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (2**31, 2**31))
    frame = parse(sys.stdin.buffer.read(), sys.argv[1])
    frame.to_feather(sys.stdout.buffer)
