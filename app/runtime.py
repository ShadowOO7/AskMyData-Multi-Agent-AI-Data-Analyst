from contextvars import ContextVar
from time import perf_counter
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    allow_remote_model: bool = False
    allow_external_tracing: bool = False
    llm_provider: str = "ollama"
    llm_model: str = "llama3.2:3b"
    ollama_base_url: str = "http://localhost:11434"
    input_usd_per_million: float | None = None
    output_usd_per_million: float | None = None
    postgres_dsn: str | None = None
    postgres_table: str | None = None


settings = Settings()
usage = ContextVar("usage", default=None)


def measured(fn):
    def invoke(state):
        start = perf_counter()
        record = dict(agent=fn.__name__, input=0, output=0, usd=0.0)
        token = usage.set(record)
        try:
            result = fn(state)
            record["seconds"] = round(perf_counter() - start, 3)
            return {**result, "metrics": state.get("metrics", []) + [record]}
        finally:
            usage.reset(token)

    return invoke


def rewrite(state):
    from app.llm import get_llm

    if not state.get("previous"):
        return {}
    previous = {k: state["previous"].get(k) for k in ("raw_query", "sql_query")}
    question = (
        get_llm()
        .invoke(
            f"Rewrite the latest question as one standalone analytics question. Resolve follow-ups using context, leave independent questions unchanged. Return only the question. Previous analysis: {str(previous)[:3000]}\nLatest: {state['raw_query']}"
        )
        .content.strip()
    )
    if len(question) > 2000:
        raise ValueError("Rewrite too long")
    return {"raw_query": question or state["raw_query"]}
