"""Run with streamlit run streamlit_app.py."""

from pathlib import Path
import pandas as pd
import streamlit as st
import os
from time import monotonic
from app.providers import secrets_store

secrets_store()
from app.datasets import DATASETS
from app.ingest import MAX_UPLOAD_MB, suggest_questions, IngestResult, _kind
from app.ratelimit import SlidingWindowLimiter
from app.usage import get_ledger, spending_cap_usd, SpendingCapExceeded
from app.export import rows_to_csv_bytes
from app.workspace import workbook_sheets, ask, read_files, profile, postgres_snapshot
from app.analysis import chart_spec, figure, forecast, report
from app.graph import build_graph
from app.runtime import settings
from app.providers import select_model, using
from app.access import session_role
from app.security import Busy, admitted, uploads

st.set_page_config(page_title="AskMyData", layout="wide")
st.html(Path(__file__).parent / "app" / "theme.css")
st.html("""
<div class="dp-brand"><span class="dp-mark" aria-hidden="true"></span><h1>AskMyData</h1></div>
<p class="dp-intro">Upload a spreadsheet or try the sample data. Ask a question in plain English and see the answer, the query behind it, and how it was checked. Ask for a chart or download your results. Your original file stays unchanged.</p>
""")
role = session_role()
ss = st.session_state
ss.setdefault("history", [])
ss.setdefault(
    "limiter",
    SlidingWindowLimiter(int(os.getenv("RATE_LIMIT_SESSION_PER_MIN", "6")), 60),
)
ss.setdefault("expires", float("inf"))
ss.setdefault("source", None)
ss.setdefault("tables", None)


@st.cache_resource
def graph():
    return build_graph()


def reset():
    ss.history = []
    for key in list(ss):
        if key.startswith("export_"):
            del ss[key]


with st.sidebar:
    st.header("Your data")
    options = ["Sample data", "Upload files"]
    if role == "POSTGRES" and settings.postgres_dsn and settings.postgres_table:
        options.append("PostgreSQL")
    source = st.radio("Source", options, label_visibility="collapsed")
    sample = (
        st.selectbox(
            "Sample dataset",
            list(DATASETS),
            format_func=lambda k: {"sales": "Sales orders", "hr": "Employees"}[k],
        )
        if source == "Sample data"
        else "sales"
    )
    files = (
        st.file_uploader(
            "CSV, TSV or Excel",
            type=["csv", "tsv", "xlsx", "xlsm"],
            accept_multiple_files=True,
        )
        if source == "Upload files"
        else []
    )
    if len(files) > 8 or sum(f.size for f in files) > min(
        25_000_000, MAX_UPLOAD_MB * 1024 * 1024
    ):
        reset()
        ss.tables = ss.source = None
        st.error(
            f"Choose up to eight files totalling {min(25, MAX_UPLOAD_MB):g} MB or less."
        )
        st.stop()
    sheets = {}
    if "sheet_names" not in ss:
        ss.sheet_names = {}
    ss.sheet_names = {
        k: v for k, v in ss.sheet_names.items() if k in {f.file_id for f in files}
    }
    for f in files:
        if f.name.lower().endswith((".xlsx", ".xlsm")):
            try:
                if f.file_id not in ss.sheet_names:
                    with admitted(uploads):
                        ss.sheet_names[f.file_id] = workbook_sheets(f.getvalue())
                names = ss.sheet_names[f.file_id]
                sheets[f.name] = st.selectbox(
                    f"Sheet · {f.name}", names, key=f"sheet_{f.file_id}"
                )
            except Exception:
                st.error(
                    "Cannot read this workbook. Try a smaller XLSX without macros."
                )
                st.stop()
    identity = (source, sample, tuple(f.file_id for f in files), tuple(sheets.items()))
    if ss.source == identity and monotonic() >= ss.expires:
        reset()
        ss.tables = None
        st.warning(
            "This snapshot expired. Remove and reselect the file or data source."
        )
        st.stop()
    refresh = source == "PostgreSQL" and st.button("Refresh snapshot")
    if identity != ss.source or refresh:
        reset()
        ss.tables = None
        ss.source = None
        try:
            if files:
                with admitted(uploads):
                    ss.tables = read_files(
                        [(f.name, f.getvalue()) for f in files], sheets
                    )
            elif source == "PostgreSQL":
                with admitted(uploads):
                    ss.tables = postgres_snapshot(
                        settings.postgres_dsn, settings.postgres_table
                    )
            ss.expires = monotonic() + 3600 if ss.tables else float("inf")
            ss.source = identity
        except SpendingCapExceeded:
            st.warning("Shared budget exhausted. Use a personal API key to continue.")
            st.stop()
        except Busy:
            st.warning("Busy or rate limit reached. Try again in a minute.")
            st.stop()
        except Exception as exc:
            st.error(
                "Check PostgreSQL settings and table size."
                if source == "PostgreSQL"
                else "Upload rejected. Check the file type, limits and contents."
            )
            st.stop()
    if source == "Upload files" and not files:
        st.info("Choose a CSV or Excel file to start.")
        st.stop()
    tables = ss.tables or {DATASETS[sample].table: pd.read_csv(DATASETS[sample].path)}
    labels = {f"{key} ({len(frame):,} rows)": key for key, frame in tables.items()}
    selection = st.selectbox("Table", list(labels), label_visibility="collapsed")
    name = labels[selection]
    if not ss.tables:
        st.caption(DATASETS[sample].description)
    else:
        st.caption("Available tables · " + " · ".join(tables))
        for note in tables[name].attrs.get("warnings", []):
            st.caption(note)
        with st.expander("See the columns"):
            st.text(", ".join(tables[name].columns))
            if tables[name].attrs.get("renamed"):
                st.json(tables[name].attrs["renamed"])
    explore = st.toggle("Explore data and trends")
    st.header("Language model")
    selection = select_model()
    if not selection.personal and selection.provider != "ollama":
        st.caption(
            f"Shared spend estimate ${get_ledger().total_usd():.3f} of ${spending_cap_usd():.2f}"
        )
    identity_model = (selection.provider, selection.model, selection.personal)
    if ss.get("identity_model") != identity_model:
        reset()
        ss.identity_model = identity_model
    use_context = st.checkbox("Use previous analysis", True)
    st.header("Privacy")
    st.caption(
        "Questions and column names reach your selected model. Avoid sensitive data. Changing models clears the chat. Uploads expire after an hour or when replaced."
    )
    if ss.history:
        st.button("Clear conversation", on_click=reset, width="stretch")
        stats = pd.DataFrame([m for _, r in ss.history for m in r["metrics"]])
        st.metric("Total processing time", f"{stats.seconds.sum():.2f} s")
        st.metric("Reported tokens", int(stats.input.sum() + stats.output.sum()))
        if stats.usd.notna().all():
            st.metric("Estimated cost", f"${stats.usd.sum():.5f}")
    if Path("outputs/benchmarks.jsonl").exists():
        with st.expander("Model benchmarks"):
            runs = pd.read_json("outputs/benchmarks.jsonl", lines=True)
            runs["pass %"] = 100 * runs.passed / runs.checks
            st.bar_chart(
                runs.groupby(["model", "questions"])["pass %"]
                .mean()
                .reset_index()
                .assign(series=lambda x: x.model + " · " + x.questions.astype(str)),
                x="series",
                y="pass %",
            )
            st.dataframe(runs, hide_index=True)

if explore:
    st.subheader("Data quality, statistics and trends")
    df = tables[name]
    st.caption(
        f"{df.duplicated().sum()} duplicate rows · {df.isna().sum().sum()} missing values"
    )
    st.dataframe(profile(df))
    st.dataframe(df.head(10), hide_index=True)
    nums = list(df.select_dtypes("number"))
    if nums:
        st.dataframe(df[nums].describe().T)
        if len(nums) > 1 and st.checkbox("Correlation heatmap"):
            st.plotly_chart(figure(df, {"kind": "heatmap"}))
        if st.checkbox("Project a linear trend"):
            date = st.selectbox(
                "Date column",
                list(df),
                index=next((i for i, k in enumerate(df) if "date" in k.lower()), 0),
            )
            value = st.selectbox("Value to sum", nums)
            periods = st.slider("Periods ahead", 1, 24, 3)
            st.caption(
                "Straight-line extrapolation of totals. No adjustment for seasonality or uncertainty."
            )
            try:
                st.line_chart(forecast(df, date, value, periods))
            except (TypeError, ValueError) as exc:
                st.warning(str(exc))

question = st.chat_input(
    "Ask a question about your data",
    max_chars=int(os.getenv("MAX_QUESTION_CHARS", "500")),
)
if not ss.history:
    st.html("""
    <div class="dp-welcome"><h2>Ask your first question</h2>
    Type it below in your own words, or start with one of these.</div>
    """)
    examples = list(DATASETS[sample].examples)
    if ss.tables:
        cols = [{"name": k, "kind": _kind(v.dtype)} for k, v in tables[name].items()]
        examples = suggest_questions(
            IngestResult(spec=None, rows=len(tables[name]), columns=cols)
        )
        if len(tables) > 1:
            examples = [f"For {name}, {q}" for q in examples]
    with st.container(key="suggestions"):
        for i in range(0, len(examples), 2):
            for column, example in zip(st.columns(2), examples[i : i + 2]):
                if column.button(example, width="stretch"):
                    question = example

if question:
    previous = None
    if use_context and ss.history:
        last = ss.history[-1][1]
        if last["validated"]:
            previous = {k: last.get(k) for k in ("raw_query", "sql_query", "evidence")}
    with st.spinner("Checking the data…"):
        try:
            if not selection.model or (
                selection.provider != "ollama" and not selection.key
            ):
                st.warning(
                    "Enter a model and the selected provider’s API key in the sidebar."
                )
                st.stop()
            if not ss.limiter.allow():
                raise Busy()
            with admitted(), using(selection):
                result = ask(graph(), question, ss.tables, previous, sample)
            if len(ss.history) >= 8:
                ss.history.pop(0)
                for k in list(ss):
                    if k.startswith("export_"):
                        del ss[k]
            ss.history.append((question, result))
            st.rerun()
        except SpendingCapExceeded:
            st.warning("Shared budget exhausted. Use a personal API key to continue.")
            st.stop()
        except Busy:
            st.warning("Busy or rate limit reached. Try again in a minute.")
            st.stop()
        except Exception as exc:
            st.error(
                f"Analysis failed ({type(exc).__name__}). Check the configured model and data source."
            )

for i, (q, r) in enumerate(ss.history):
    with st.chat_message("user"):
        st.text(q)
    with st.chat_message("assistant"):
        st.text(r["final_answer"])
        if r.get("validated"):
            st.caption(
                "Summary checked against result rows. Review the SQL to confirm the interpretation."
            )
            if not (r.get("narration_check") or {}).get("ok", True):
                st.warning("Check the reported numbers against the result table.")
            frame = pd.DataFrame(r["sql_result"])
            spec = r.get("chart_spec") or chart_spec(frame, q)
            if spec and (
                r.get("needs_chart") or st.checkbox("Show chart", key=f"plot{i}")
            ):
                if spec["kind"] == "metric":
                    st.metric(spec["y"], frame.iloc[0][spec["y"]])
                else:
                    st.plotly_chart(figure(frame, spec), key=f"chart{i}")
            st.dataframe(frame, hide_index=True)
            with st.container(horizontal=True):
                st.download_button(
                    "Download CSV",
                    rows_to_csv_bytes(r["sql_result"]),
                    "results.csv",
                    "text/csv",
                    key=f"csv{i}",
                )
                for fmt in ["xlsx", "pdf"]:
                    key = f"export_{i}_{fmt}"
                    if st.button(f"Prepare {fmt.upper()}", key=f"make{i}{fmt}"):
                        for old in list(ss):
                            if old.startswith("export_"):
                                del ss[old]
                        ss[key] = report(
                            frame, q, r["final_answer"], r.get("sql_query"), fmt
                        )
                    if key in ss:
                        st.download_button(
                            f"Download {fmt.upper()}",
                            ss[key],
                            f"analysis-{i + 1}.{fmt}",
                            key=f"save{i}{fmt}",
                        )
        with st.expander(f"Analysis details · {r.get('sql_retry_count', 0)} retries"):
            st.text(r["raw_query"])
            if r.get("sql_query"):
                st.code(r["sql_query"], language="sql")
            st.text(r.get("validation_notes", ""))
            st.dataframe(r["metrics"], hide_index=True)
            st.json(
                {
                    k: r.get(k)
                    for k in ("business_context", "trace", "attempts", "evidence")
                }
            )
