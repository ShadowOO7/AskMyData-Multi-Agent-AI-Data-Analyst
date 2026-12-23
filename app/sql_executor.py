"""
Hardened SQL execution - layers 2 and 3 (layer 1 is app/guardrail.py).

Layer 2, engine hardening (holds even if the static validator is fooled):
  * the data lives in a DuckDB FILE built from the CSV and re-opened read_only=True,
    so INSERT/UPDATE/DELETE/DROP/ATTACH-to-write cannot succeed
  * SET enable_external_access=false : read_csv('/etc/passwd'), FROM 'x.csv', COPY ... TO,
    ATTACH, INSTALL/LOAD all fail inside the engine
  * SET lock_configuration=true      : the settings above cannot be switched back by SQL
  * extension auto-install/auto-load and community extensions switched off (best effort)
Layer 3, resource limits: memory_limit, a result row cap (fetchmany), and a wall-clock
timeout enforced by con.interrupt() from a timer thread.

Fails CLOSED: if enable_external_access / lock_configuration cannot be applied or verified,
connecting raises instead of silently running unhardened.

NOTE: written against DuckDB's documented API ("Securing DuckDB" guide). Run
`pytest tests/test_sql_executor.py` after installing duckdb to verify on your version.
"""

from __future__ import annotations

import hashlib
import re
import json
import os
import tempfile
import threading
import time
from datetime import date, datetime, time as dtime
from decimal import Decimal
from pathlib import Path

from app.datasets import DatasetSpec
from app.guardrail import validate_sql

_DEFAULT_MAX_ROWS = int(os.environ.get("DATAPILOT_MAX_ROWS", "1000"))
_DEFAULT_TIMEOUT_S = float(os.environ.get("DATAPILOT_QUERY_TIMEOUT", "8"))

_CONNECTION_LOCK = threading.Lock()
_CONNECTIONS: dict[str, dict] = {}


def _jsonable(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime, date, dtime)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).hex()
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    return str(v)


def _cache_dir() -> Path:
    return Path(os.environ.get("DATAPILOT_CACHE_DIR") or Path(tempfile.gettempdir()) / "datapilot_db")


class SQLExecutor:
    def __init__(self, dataset: DatasetSpec, *, max_rows: int = _DEFAULT_MAX_ROWS, timeout_s: float = _DEFAULT_TIMEOUT_S,
                 memory_limit: str = "512MB", use_static_guardrail: bool = True, harden_engine: bool = True,
                 cache_dir: Path | None = None):
        self.dataset = dataset
        self.max_rows, self.timeout_s, self.memory_limit = max_rows, timeout_s, memory_limit
        self.use_static_guardrail, self.harden_engine = use_static_guardrail, harden_engine
        self.cache_dir = Path(cache_dir) if cache_dir else _cache_dir()
        self._con = None
        self._connection_key: str | None = None
        self._report: dict = {}

    # ------------------------------------------------------------------ database file
    def _db_path(self) -> Path:
        digest = hashlib.sha256(self.dataset.path.read_bytes()).hexdigest()[:12]
        return self.cache_dir / f"{self.dataset.name}-{digest}.duckdb"

    def _ensure_db(self) -> Path:
        import duckdb
        path = self._db_path()
        if path.exists():
            return path
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.building")
        tmp.unlink(missing_ok=True)
        con = duckdb.connect(str(tmp))
        try:
            if self.dataset.abs_path and self.dataset.path.suffix==".parquet":
                for source in self.dataset.path.parent.glob("t_*.parquet"):
                    if not re.fullmatch("t_[a-z0-9_]+",source.stem):raise ValueError("Invalid table")
                    con.execute(f"CREATE TABLE {source.stem} AS FROM read_parquet(?)",[str(source)])
            else:
                csv_literal = str(self.dataset.path).replace("'", "''")
                con.execute(f'CREATE TABLE "{self.dataset.table}" AS SELECT * FROM read_csv_auto(\'{csv_literal}\')')
        finally:
            con.close()
        os.replace(tmp, path)
        return path

    # ------------------------------------------------------------------ connection + hardening
    def _connect(self):
        if self._con is not None:
            return self._con
        import duckdb
        path = self._ensure_db()
        key = str(path)
        with _CONNECTION_LOCK:
            entry = _CONNECTIONS.get(key)
            if entry is not None:
                entry["refs"] += 1
                self._con = entry["con"]
                self._connection_key = key
                self._report = dict(entry["report"])
                return self._con

            con = duckdb.connect(str(path), read_only=True)
            try:
                if self.harden_engine:
                    self._harden(con, duckdb)
                _CONNECTIONS[key] = {"con": con, "refs": 1, "report": dict(self._report)}
                self._con = con
                self._connection_key = key
                return con
            except Exception:
                con.close()
                raise

    def _harden(self, con, duckdb) -> None:
        report = {}
        steps = [
            ("enable_external_access", "false", True),
            ("autoinstall_known_extensions", "false", False),
            ("autoload_known_extensions", "false", False),
            ("allow_community_extensions", "false", False),
            ("memory_limit", f"'{self.memory_limit}'", False),
            ("threads", "2", False),
        ]
        for name, value, mandatory in steps:
            try:
                con.execute(f"SET {name}={value}")
                report[name] = "set"
            except duckdb.Error as e:
                if mandatory:
                    raise RuntimeError(f"Could not apply mandatory hardening 'SET {name}={value}': {e}") from e
                report[name] = f"skipped ({type(e).__name__})"
        try:
            con.execute("SET lock_configuration=true")
            report["lock_configuration"] = "set"
        except duckdb.Error as e:
            raise RuntimeError(f"Could not lock DuckDB configuration: {e}") from e
        value = con.execute("SELECT current_setting('enable_external_access')").fetchone()[0]
        if str(value).lower() not in ("false", "0"):
            raise RuntimeError(f"enable_external_access is still {value!r} after hardening; refusing to run")
        report["verified_enable_external_access"] = False
        self._report = report

    def hardening_report(self) -> dict:
        self._connect()
        return dict(self._report)

    # ------------------------------------------------------------------ public API
    def schema(self) -> dict:
        con = self._connect()
        cur = con.cursor()
        try:
            if self.dataset.path.suffix==".parquet":
                names=[r[0] for r in cur.execute("SHOW TABLES").fetchall()]
                return {"table":", ".join(names),"columns":[dict(prefix=name+".",name=r[0],type=r[1]) for name in names for r in cur.execute(f"DESCRIBE {name}").fetchall()]}
            rows = cur.execute(f'DESCRIBE "{self.dataset.table}"').fetchall()
        finally:
            cur.close()
        return {"table": self.dataset.table, "columns": [{"name": r[0], "type": r[1]} for r in rows]}

    def execute(self, sql: str) -> dict:
        t0 = time.perf_counter()
        base = {"error": None, "rows": [], "truncated": False, "blocked": False, "category": "", "elapsed_s": 0.0}

        if self.use_static_guardrail:
            decision = validate_sql(sql)
            if not decision.allowed:
                return {**base, "error": f"[BLOCKED_SQL] {decision.reason}", "blocked": True,
                        "category": decision.category, "elapsed_s": time.perf_counter() - t0}

        import duckdb
        con = self._connect()
        cur = con.cursor()
        timer = threading.Timer(self.timeout_s, cur.interrupt)
        timer.start()
        try:
            if self.use_static_guardrail:
                statements=cur.extract_statements(sql)
                if len(statements)!=1 or statements[0].type!=duckdb.StatementType.SELECT:
                    return {**base,"error":"[BLOCKED_SQL] Expected a single SELECT","blocked":True,"category":"statement"}
            cur.execute(sql)
            if cur.description is None:
                rows, truncated = [], False
            else:
                cols = [d[0] for d in cur.description]
                if len(cols)>200 or len(set(cols))!=len(cols):
                    return {**base,"error":"Use up to 200 uniquely named output columns."}
                fetched=[]
                size=0
                while len(fetched)<=self.max_rows:
                    row=cur.fetchone()
                    if row is None:break
                    size+=len(json.dumps(row,default=str))
                    if size>2000000:return {**base,"error":"Result too large. Filter or aggregate."}
                    fetched.append(row)
                truncated = len(fetched) > self.max_rows
                rows = [dict(zip(cols, (_jsonable(x) for x in r))) for r in fetched[: self.max_rows]]
            return {**base, "rows": rows, "truncated": truncated, "elapsed_s": time.perf_counter() - t0}
        except duckdb.Error as e:
            interrupted = type(e).__name__ == "InterruptException" or "interrupt" in str(e).lower()
            tag = "[SQL_TIMEOUT]" if interrupted else "[SQL_ERROR]"
            msg = f"query exceeded {self.timeout_s:.0f}s and was interrupted" if interrupted else f"{type(e).__name__}: {e}"
            return {**base, "error": f"{tag} {msg}", "elapsed_s": time.perf_counter() - t0}
        finally:
            timer.cancel()
            try:
                cur.close()
            except Exception:
                pass

    def close(self) -> None:
        if self._con is None:
            return
        with _CONNECTION_LOCK:
            key = self._connection_key
            entry = _CONNECTIONS.get(key) if key is not None else None
            if entry is None:
                self._con.close()
            else:
                entry["refs"] -= 1
                if entry["refs"] == 0:
                    entry["con"].close()
                    del _CONNECTIONS[key]
            self._con = None
            self._connection_key = None
