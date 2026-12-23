# AskMyData

Ask questions about the sample sales data, your spreadsheets or a PostgreSQL snapshot. Inspect the query and results, explore data quality, and download an analysis as Excel or PDF.

## Run locally

Use Python 3.11 and a running Ollama service with the selected model. For a fresh checkout run these commands from the repository root.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m app.security  # only when .env does not already exist
ollama pull llama3.2:3b
python -m streamlit run streamlit_app.py
```

The Streamlit demo opens without sign-in. Only private deployments with ASKMYDATA_PRIVATE=true require a UI token. For an existing .env, generate separate tokens with a password manager (at least 32 random characters). See [Security](SECURITY.md). If Ollama is stopped, run `ollama serve` in another terminal. The model defaults to `llama3.2:3b`. See [.env.example](.env.example) for OpenAI, optional Langfuse callbacks and price settings. Restart after changing configuration.

## Explore a dataset

1. Try “Chart total sales by region” and then “Break that down by category”. The rewriter receives the previous successful turn's question and query when the last turn succeeded. Inspect the rewritten question in Analysis details. Disable context for independent questions.
2. Select Upload files for up to eight CSV or XLSX files totalling 25 MB. Each file becomes one table with a normalized name such as `t_orders`. Excel uses the first sheet. Each table supports up to 100,000 rows and 200 columns. Check inferred types and missing values in the explorer. For joins, specify the shared keys and check for duplicated totals.
3. For private PostgreSQL access, set ASKMYDATA_PRIVATE=true and configure POSTGRES_DSN and POSTGRES_TABLE in .env. Use a read-only account and a table or view of up to 100,000 rows. The UI loads a snapshot called `t_postgres`. Use Refresh snapshot to reload it. Generated SQL runs in DuckDB.
4. Explore summary statistics and numeric correlations. Linear trend projection uses a least-squares fit to sums over at least four evenly spaced dates. Use an actual date column. The projection has no seasonal adjustment, validation or confidence interval.
5. Use Show chart or ask for a chart. Plotly selects axes heuristically. Review them before drawing conclusions. Excel includes result and summary sheets. The PDF is a text report with basic Latin font coverage. Prefer Excel for wide tables and multilingual results.

## How answers are checked

LangGraph runs a follow-up rewriter, deterministic planner, SQL or Python agent, validator, optional chart agent, interpreter and fact checker. Sample sales uses offline keyword definitions and the Python correlation worker. Custom datasets use their own schema and SQL including DuckDB CORR. Session frames are copied to temporary Parquet files for each question and removed when it finishes. Switching data sources clears conversation history.

The MCP SQL worker materializes the data, disables external access and checks queries before execution. Results above 5,000 rows require filtering or aggregation. The validator checks empty results, nulls and explicitly mentioned column names. The SQL agent gets up to two corrections with error-specific guidance. Exact repeated failures and tool failures stop early.

For a single row, the answer shows its fields. For multiple rows, the model selects from facts computed across the full result. The checker requires an exact match, retries the selection once and falls back to computed text. This checks reported values and row counts. It cannot establish that the model chose the right filters, joins, metrics or business definition. Review the SQL and evidence.

Use trusted files and local users only. The public demo excludes PostgreSQL. API authentication remains mandatory. Questions, schemas and result details can reach the configured model and tracing service. Keep secrets out of inputs. SQL restrictions and timeouts are defense in depth and do not provide process isolation for hostile workloads.

## API and containers

Set ASKMYDATA_API_TOKEN in the client shell to the matching value from .env.

```sh
python -m uvicorn app.api:app
curl http://127.0.0.1:8000/health
curl -H "Authorization: Bearer $ASKMYDATA_API_TOKEN" -H 'Content-Type: application/json' -d '{"question":"Total sales by region"}' http://127.0.0.1:8000/ask
```

The stateless API serves sample sales. Use Streamlit for custom data and conversation. Run `docker compose up --build` for both services on loopback ports 8501 and 8000. Configure DOCKER_OLLAMA_URL if your model server is unreachable at host.docker.internal. The glossary runs locally.

## Verify and compare

```sh
python -m pytest -q
python -m tests.test_sql_guardrail
python -m tests.eval_harness
LLM_MODEL=llama3.2:3b python -m tests.eval_harness --full
```

The first two commands require no model. The default live suite has five questions and nine checks. The full suite adds 48 regional aggregations with pandas ground truth. Repeat with another installed model to compare the sidebar benchmark results. Runs append to outputs/benchmarks.jsonl. Compare like-sized suites. Token counts depend on provider reporting and USD estimates require configured rates. The UI displays per-agent timings under Analysis details.

GitHub Actions runs offline tests, Ruff correctness checks and Compose validation. Run `pre-commit install` to enable the optional local checks. The original CLI remains available via `python -m app.main`.

See the [original architecture and build history](docs/original-build.md) and [debugging journal](TESTING.md) for the earlier fixed-dataset implementation.

## Switching models

Choose Ollama, OpenAI or NVIDIA in the sidebar. Ollama runs on the machine hosting Streamlit. For offline work, start Ollama locally and download the model before disconnecting. A hosted Streamlit server cannot use Ollama on your laptop through localhost.

For Streamlit Community Cloud, use the deployed app's Settings → Secrets. Locally use .streamlit/secrets.toml or .env. Preserve existing secrets. Anyone with access to the public app can consume configured provider credits. Set provider spending limits. Example root-level TOML entries follow. Omit unused credentials and replace the placeholders.

```toml
LLM_PROVIDER = "ollama"
OPENAI_API_KEY = "<OpenAI key>"
NVIDIA_API_KEY = "<NVIDIA key>"
OPENAI_MODEL = "gpt-4o-mini"
NVIDIA_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
```

To default to a hosted model set LLM_PROVIDER to openai or nvidia. Provider-specific keys take precedence over LLM_API_KEY for the configured provider. The masked personal key field is session-only. Anyone with UI access can use a configured key against its provider. Switching models clears conversation history. CLI and API clients still require ALLOW_REMOTE_MODEL=true for remote models.
