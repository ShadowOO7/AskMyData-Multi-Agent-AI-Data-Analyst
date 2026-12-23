"""Session-owned frames. Only the SQL worker gets the temporary snapshot."""

import re
import subprocess, sys, os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pandas as pd

SAMPLE = Path(__file__).resolve().parents[1] / "data/sales.csv"


def read_files(files):
    tables = {}
    if len(files) > 8 or sum(len(data) for _, data in files) > 25000000:
        raise ValueError("Choose up to eight files totalling 25 MB or less.")
    for name, data in files:
        table = "t_" + re.sub("[^a-z0-9_]", "_", Path(name).stem.lower())[:48]
        if table in tables:
            raise ValueError("Choose files with distinct names.")
        worker = Path(__file__).with_name("upload_worker.py")
        env = {
            k: os.environ[k]
            for k in ("PATH", "SYSTEMROOT", "TMPDIR")
            if k in os.environ
        }
        env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
        try:
            parsed = subprocess.run(
                [sys.executable, str(worker), Path(name).suffix.lower()],
                input=data,
                capture_output=True,
                timeout=20,
                env=env,
                check=True,
            )
        except (subprocess.SubprocessError, OSError):
            raise ValueError("Invalid file or upload limit exceeded.") from None
        frame = pd.read_feather(BytesIO(parsed.stdout))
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


def ask(graph, question, tables=None, previous=None):
    if not question.strip() or len(question) > 2000:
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
        result = graph.invoke(
            dict(
                raw_query=question,
                dataset_name=", ".join(tables or ["sales"]),
                snapshot=directory if tables else None,
                previous=previous,
                interactive=True,
                trace=[],
                status="pending",
            )
        )
        result.pop("snapshot", None)
        result.pop("previous", None)
        return result
