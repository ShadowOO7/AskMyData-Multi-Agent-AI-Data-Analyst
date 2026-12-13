# Container for Hugging Face Spaces (Docker SDK) or Google Cloud Run. UNTESTED by the author: see HOSTING.md.
# Public-site defaults: visitors bring their own API key, no embedding model (keyword memory), uploads in /tmp.
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 MPLBACKEND=Agg PORT=8080 \
    DATAPILOT_CACHE_DIR=/app/.cache DATAPILOT_REQUIRE_USER_KEY=1 DATAPILOT_MEMORY_BACKEND=keyword
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
# bake in the read-only DuckDB files for the two sample datasets
RUN python -c "from app.datasets import DATASETS; from app.sql_executor import SQLExecutor; [SQLExecutor(d)._ensure_db() for d in DATASETS.values()]"
RUN useradd -m appuser && chown -R appuser /app
USER appuser
EXPOSE 8080
CMD streamlit run streamlit_app.py --server.port=${PORT} --server.address=0.0.0.0 --server.headless=true --browser.gatherUsageStats=false
