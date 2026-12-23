"""Session-owned frames. Only the SQL worker gets the temporary snapshot."""

import re
import subprocess, sys, os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pandas as pd

SAMPLE = Path(__file__).resolve().parents[1] / "data/sales.csv"


import json


def worker(data, suffix, *args):
    script = Path(__file__).with_name("upload_worker.py")
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "SYSTEMROOT",
            "TMPDIR",
            "DATAPILOT_MAX_UPLOAD_ROWS",
            "DATAPILOT_MAX_UPLOAD_COLS",
            "DATAPILOT_MAX_UPLOAD_MB",
        )
        if k in os.environ
    }
    env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    try:
        return subprocess.run(
            [sys.executable, str(script), suffix, *args],
            input=data,
            capture_output=True,
            timeout=20,
            env=env,
            check=True,
        ).stdout
    except (subprocess.SubprocessError, OSError):
        raise ValueError("Invalid file or upload limit exceeded.") from None


def workbook_sheets(data):
    return json.loads(worker(data, ".xlsx", "list"))


def read_files(files, sheets=None):
    tables = {}
    if len(files) > 8 or sum(len(data) for _, data in files) > 25000000:
        raise ValueError("Choose up to eight files totalling 25 MB or less.")
    for name, data in files:
        table = "t_" + re.sub("[^a-z0-9_]", "_", Path(name).stem.lower())[:48]
        if table in tables:
            raise ValueError("Choose files with distinct names.")
        output = worker(
            data, Path(name).suffix.lower(), "read", (sheets or {}).get(name, "")
        )
        meta, body = output.split(b"\n", 1)
        frame = pd.read_feather(BytesIO(body))
        frame.attrs.update(json.loads(meta))
        if (
            sum(t.memory_usage(deep=True).sum() for t in tables.values())
            + frame.memory_usage(deep=True).sum()
            > 128_000_000
        ):
            raise ValueError("Combined table size exceeds limit")
        tables[table] = frame
    return tables


def postgres_snapshot(dsn, table):
    import psycopg
    from psycopg import sql

    with psycopg.connect(dsn, connect_timeout=5) as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout = '15s'")
        cur = db.execute(
            sql.SQL("SELECT * FROM {} LIMIT 100001").format(
                sql.Identifier(*table.split("."))
            )
        )
        df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
        if df.empty or len(df) > 100000:
            raise ValueError("Choose a nonempty view with up to 100,000 rows.")
        return {"t_postgres": df}


def profile(df):
    return pd.DataFrame(
        {
            "type": df.dtypes.astype(str),
            "missing": df.isna().sum(),
            "distinct": df.nunique(),
            "example": [
                str(s.dropna().iloc[0])[:80] if s.count() else "" for _, s in df.items()
            ],
        },
        index=df.columns,
    )


def ask(graph, question, tables=None, previous=None, sample="sales"):
    if not question.strip() or len(question) > min(
        2000, int(os.getenv("MAX_QUESTION_CHARS", "500"))
    ):
        raise ValueError("Invalid question")
    with TemporaryDirectory() as directory:
        if tables:
            with duckdb.connect() as con:
                for name, frame in tables.items():
                    if not re.fullmatch("t_[a-z0-9_]+", name):
                        raise ValueError("Invalid table name")
                    con.register("source_frame", frame)
                    con.execute(
                        "COPY source_frame TO ? (FORMAT PARQUET)",
                        [str(Path(directory) / (name + ".parquet"))],
                    )
                    con.unregister("source_frame")
            from uuid import uuid4
            from app.datasets import DatasetSpec, register_upload, unregister_upload
            from app.mcp_client import forget_dataset

            sample = "up_" + uuid4().hex
            first = next(iter(tables))
            path = Path(directory) / (first + ".parquet")
            import time

            register_upload(
                DatasetSpec(
                    sample,
                    path.name,
                    first,
                    "Session tables",
                    abs_path=str(path),
                    created_at=time.time(),
                    data_hints="Use shared keys for joins. Use CORR for correlations.",
                )
            )
        try:
            from app.pipeline import initial_state

            result = graph.invoke(
                {
                    **initial_state(question, sample),
                    "snapshot": bool(tables),
                    "interactive": True,
                    "previous": previous,
                }
            )
            result.pop("previous", None)
            return result
        finally:
            if tables:
                forget_dataset(sample)
                unregister_upload(sample)
