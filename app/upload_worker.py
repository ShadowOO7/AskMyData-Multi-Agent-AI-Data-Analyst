"""Parse one upload in a short-lived worker without application credentials."""

import csv
import sys
import zipfile
from io import BytesIO, StringIO


def parse(data, suffix):
    if suffix == ".xlsx":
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
    elif suffix == ".csv":
        if b"\0" in data:
            raise ValueError("Invalid text")
        for i, row in enumerate(
            csv.reader(StringIO(data.decode("utf-8-sig")), strict=True)
        ):
            if i > 100000 or len(row) > 200:
                raise ValueError("CSV too large")
    else:
        raise ValueError("Unsupported type")
    import pandas as pd

    reader = pd.read_csv if suffix == ".csv" else pd.read_excel
    df = reader(BytesIO(data), nrows=100001)
    if (
        df.empty
        or len(df) > 100000
        or len(df.columns) > 200
        or df.memory_usage(deep=True).sum() > 64_000_000
    ):
        raise ValueError("Table too large")
    df.columns = df.columns.map(str)
    if df.columns.str.lower().duplicated().any() or any(
        len(c) > 128 or not c.isprintable() for c in df
    ):
        raise ValueError("Invalid headers")
    return df


if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (2**31, 2**31))
    frame = parse(sys.stdin.buffer.read(), sys.argv[1])
    frame.to_feather(sys.stdout.buffer)
