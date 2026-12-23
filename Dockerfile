FROM python:3.11-slim
WORKDIR /srv
COPY requirements.txt requirements.lock .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m pilot && chown pilot /srv
COPY app app
COPY data/sales.csv data/sales.csv
COPY streamlit_app.py .
COPY .streamlit/config.toml .streamlit/config.toml
USER pilot
CMD ["streamlit","run","streamlit_app.py","--server.address=0.0.0.0"]
