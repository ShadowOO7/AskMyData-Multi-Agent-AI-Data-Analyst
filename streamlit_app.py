"""
SQL for Everybody - ask questions about your own spreadsheet in plain English.

    streamlit run streamlit_app.py

A thin layer over the same pipeline the tests and the evaluation use: upload a CSV or Excel file (or use a sample),
ask a question, read the answer with the SQL behind it, and, if the result can be charted, choose whether to see a chart.

Safety for a public site: the file is only ever read (never written back), uploads live in a private temp folder and expire,
visitors can bring their own API key (kept in memory for one question, never saved), and per-session / global rate limits
plus the spending cap protect the host's key. See HOSTING.md.
"""

import base64
import hashlib
import os
import uuid
from contextlib import nullcontext

import pandas as pd
import streamlit as st

st.set_page_config(page_title="SQL for Everybody", page_icon="\U0001F4D0", layout="centered", initial_sidebar_state="expanded")


def _load_secrets_into_env() -> None:
    """Streamlit Community Cloud keeps secrets in st.secrets; the app reads environment variables. Bridge them."""
    try:
        for key, value in st.secrets.items():
            if isinstance(value, (str, int, float, bool)) and key not in os.environ:
                os.environ[key] = str(value)
    except Exception:
        pass


_load_secrets_into_env()

from app import ui_theme as ui  # noqa: E402
from app.agents.chart_agent import is_chartable, make_chart, suggest_chart_kind  # noqa: E402
from app.datasets import DATASETS, UPLOADS  # noqa: E402
from app.export import rows_to_csv_bytes  # noqa: E402
from app.graph import build_graph  # noqa: E402
from app.ingest import IngestError, MAX_UPLOAD_MB, cleanup_upload, ingest_upload, list_sheets, suggest_questions  # noqa: E402
from app.llm import LLMConfig, current_model, current_provider, redact_secrets, user_key_required, user_llm  # noqa: E402
from app.observability import save_trace  # noqa: E402
from app.pipeline import run_question  # noqa: E402
from app.ratelimit import SlidingWindowLimiter  # noqa: E402
from app.usage import SpendingCapExceeded, get_ledger, spending_cap_usd  # noqa: E402

MAX_QUESTION_CHARS = int(os.getenv("MAX_QUESTION_CHARS", "500"))
SAMPLE_LABELS = {"sales": "Sales orders (20 rows)", "hr": "Employees (40 rows)"}
SAMPLE_SHORT = {"sales": "Sales orders", "hr": "Employees"}


@st.cache_resource
def get_graph():
    return build_graph()


@st.cache_resource
def global_limiter():
    return SlidingWindowLimiter(int(os.getenv("RATE_LIMIT_GLOBAL_PER_MIN", "20")), 60.0)


@st.cache_resource
def session_limiter():
    return SlidingWindowLimiter(int(os.getenv("RATE_LIMIT_SESSION_PER_MIN", "6")), 60.0)


def md(html_text: str) -> None:
    st.markdown(html_text, unsafe_allow_html=True)


def read_chart_b64(path):
    """Read a chart image into memory and delete the file, so nothing from a visitor's data lingers on disk."""
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode()
    except OSError:
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


ss = st.session_state
ss.setdefault("sid", uuid.uuid4().hex)
ss.setdefault("history", [])
ss.setdefault("counter", 0)
ss.setdefault("upload", None)
ss.setdefault("upload_sig", None)
ss.setdefault("upload_error", None)

md(ui.theme_style_block())

# ------------------------------------------------------------------ drawer: data and model
active, active_label, suggestions = None, "", []
with st.sidebar:
    md(ui.side_title_html("Your data"))
    source = st.radio("Where is your data?", ["Sample data", "My own file"], label_visibility="collapsed")

    if source == "Sample data":
        sample = st.selectbox("Sample", list(DATASETS), format_func=lambda n: SAMPLE_LABELS.get(n, n), label_visibility="collapsed")
        spec = DATASETS[sample]
        md(ui.small_html(spec.description))
        active, active_label, suggestions = sample, SAMPLE_SHORT.get(sample, sample), list(spec.examples)
    else:
        uploaded = st.file_uploader("Drop a CSV or Excel file", type=["csv", "tsv", "xlsx", "xlsm"],
                                    help=f"Up to {MAX_UPLOAD_MB:g} MB. Your file is only read, never changed.")
        if uploaded is None:
            if ss.upload is not None:
                cleanup_upload(ss.upload.spec.name)
            ss.upload, ss.upload_sig, ss.upload_error = None, None, None
        else:
            data = uploaded.getvalue()
            sheet, sheets = None, []
            try:
                sheets = list_sheets(data, uploaded.name)
            except IngestError as e:
                ss.upload_error = str(e)
            if len(sheets) > 1:
                sheet = st.selectbox("Which sheet?", sheets)
            elif sheets:
                sheet = sheets[0]
            sig = (uploaded.name, hashlib.sha1(data).hexdigest(), sheet)
            if ss.upload_sig != sig:
                if ss.upload is not None:
                    cleanup_upload(ss.upload.spec.name)
                ss.upload, ss.upload_error, ss.upload_sig = None, None, sig
                try:
                    with st.spinner("Reading your file..."):
                        ss.upload = ingest_upload(data, uploaded.name, sheet)
                except IngestError as e:
                    ss.upload_error = str(e)

        if ss.upload_error:
            md(ui.notice_html("error", "That file could not be used", ss.upload_error))
        result = ss.upload
        if result is not None and result.spec.name not in UPLOADS:
            md(ui.notice_html("warn", "Your file expired", "Files are removed after an hour. Drop it in again to continue."))
            ss.upload, ss.upload_sig, result = None, None, None
        if result is not None:
            active, active_label, suggestions = result.spec.name, result.filename, suggest_questions(result)
            md(ui.facts_html(result.rows, len(result.columns)))
            for w in result.warnings:
                md(ui.small_html(w))
            with st.expander("See the columns"):
                md(ui.schema_html(result.columns))
                if result.renamed:
                    md(ui.small_html("Renamed so they work in queries: " + ", ".join(f"{a} -> {b}" for a, b in list(result.renamed.items())[:12])))

    md(ui.side_title_html("Language model"))
    required = user_key_required()
    cfg, key_text = None, ""
    if required:
        use_own = True
        md(ui.small_html("This site does not provide a model. Use your own API key. It is kept in memory for one question at a time and never saved."))
    else:
        use_own = st.toggle("Use my own API key", value=False, help="Your key is used for your questions only and never saved.")
    if use_own:
        provider = st.selectbox("Provider", ["openai", "nvidia"], format_func=lambda p: {"openai": "OpenAI", "nvidia": "NVIDIA (Nemotron)"}[p])
        model_text = st.text_input("Model (optional)", value="", placeholder=current_model(provider))
        key_text = st.text_input("API key", type="password")
        if key_text.strip():
            cfg = LLMConfig(provider, key_text.strip(), model_text.strip())
    else:
        md(ui.small_html(f"Using the site's model ({current_provider()}, {current_model()}). It is shared, so questions are rate limited."))
    spent, cap = get_ledger().total_usd(), spending_cap_usd()
    if not use_own and spent > 0:
        md(ui.small_html(f"Shared budget used: ${spent:.2f} of ${cap:.2f}."))

    md(ui.side_title_html("Privacy"))
    md(ui.small_html("Your question, the column names and the rows in the answer are sent to the model provider you use. "
                     "Please do not upload sensitive data to a public site. Files are deleted after an hour or when you replace them."))

# ------------------------------------------------------------------ main sheet
md(ui.hero_html())

ready_for_data = active is not None
ready_for_model = (cfg is not None) if use_own else True
if not ready_for_data:
    md(ui.empty_state_html("Start with some data",
                           "Choose a sample in the sidebar, or switch to My own file and drop in a CSV or Excel file."))
elif not ready_for_model:
    md(ui.empty_state_html("One more step", "Add your API key in the sidebar and you can start asking questions."))
elif not ss.history:
    md(ui.empty_state_html("Ask your first question", "Type it below in your own words, or start with one of these."))

if ready_for_data and ready_for_model and suggestions:
    cols = st.columns(2)
    for i, text in enumerate(suggestions[:6]):
        if cols[i % 2].button(text, key=f"sg-{active}-{i}", use_container_width=True):
            ss.pending_question = text

typed = st.chat_input("Ask a question about your data", disabled=not (ready_for_data and ready_for_model),
                      max_chars=MAX_QUESTION_CHARS)
question = typed or ss.pop("pending_question", None)

if question and ready_for_data and ready_for_model:
    if not session_limiter().allow(ss.sid):
        md(ui.notice_html("warn", "Slow down a little", f"Please wait about {session_limiter().retry_after(ss.sid):.0f} seconds and ask again."))
    elif not use_own and not global_limiter().allow("global"):
        md(ui.notice_html("warn", "The site is busy", f"Please try again in about {global_limiter().retry_after('global'):.0f} seconds, or add your own API key."))
    else:
        try:
            with st.spinner("Reading your data, writing the query, checking the result..."):
                with (user_llm(cfg) if cfg else nullcontext(None)) as token:
                    out = run_question(get_graph(), question, active, run_token=token)
            if active in DATASETS:                                   # never keep a visitor's data in the trace folder
                save_trace(out, question[:40])
            rows = (out.get("sql_result") or [])[:1000]
            chart_b64 = read_chart_b64(out.get("chart_path"))
            nc = out.get("narration_check") or {}
            attempts = out.get("attempts") or []
            ss.counter += 1
            ss.history.append({
                "id": ss.counter, "question": question, "label": active_label, "dataset": active,
                "answer": (out.get("final_answer") or "").split("\n\n[Chart saved to")[0],
                "status": out.get("status"), "attempts": max(1, len(attempts)),
                "sql": out.get("sql_query"), "python": bool(out.get("used_python")), "notes": out.get("validation_notes") or "",
                "attempt_log": [(a.get("sql"), a.get("error")) for a in attempts], "rows": rows, "chart_b64": chart_b64,
                "kind": suggest_chart_kind(rows), "chartable": bool(out.get("status") == "done" and not chart_b64 and is_chartable(rows)),
                "narration": None if nc.get("ok", True) else "One number in this answer may not match the table. Trust the table.",
            })
        except SpendingCapExceeded:
            md(ui.notice_html("warn", "The shared budget is used up for now",
                              "Add your own API key in the sidebar to keep going, or come back later."))
        except Exception as e:
            msg = redact_secrets(f"{type(e).__name__}: {e}", key_text)
            md(ui.notice_html("error", "Something went wrong while answering", msg + " Try rephrasing the question or a smaller file."))

# ------------------------------------------------------------------ answers, newest first
for item in reversed(ss.history):
    md(ui.answer_card_html(item["question"], item["answer"], item["status"], item["attempts"], item["label"],
                           chart_b64=item["chart_b64"], narration_warning=item["narration"]))
    rows = item["rows"]
    if rows:
        df = pd.DataFrame(rows)
        st.dataframe(df.head(50), use_container_width=True, hide_index=True)
        if len(df) > 50:
            st.caption(f"Showing the first 50 of {len(df):,} rows. The download has all of them.")
        st.download_button("Download the table as CSV", rows_to_csv_bytes(rows), "result.csv", "text/csv", key=f"dl-{item['id']}")
    if item["chartable"]:
        md(ui.chart_offer_html(item["kind"]))
        if st.button("Yes, show the chart", key=f"chart-{item['id']}", type="primary"):
            with st.spinner("Drawing the chart..."):
                made = make_chart(rows, item["question"])
                b64 = read_chart_b64(made.get("path"))
            if b64:
                item["chart_b64"], item["chartable"] = b64, False
                st.rerun()
            else:
                md(ui.notice_html("error", "The chart could not be drawn", str(made.get("error") or "Please try again.")))
    with st.expander("See the SQL and how it was checked"):
        if item["sql"]:
            st.code(item["sql"], language="text" if item["python"] else "sql")
        if item["notes"]:
            md(ui.small_html(item["notes"]))
        failed = [(s, e) for s, e in item["attempt_log"] if e]
        if failed:
            md(ui.small_html(f"{len(failed)} earlier attempt(s) did not work and were corrected or stopped:"))
            for s, e in failed[:3]:
                md(ui.small_html(f"{(s or 'no query')[:160]} -> {str(e)[:160]}"))
        md(ui.small_html("Only read-only queries can run, and your file is opened read-only, so nothing in it can be changed."))
    st.markdown("<div style='height:1.4rem'></div>", unsafe_allow_html=True)
