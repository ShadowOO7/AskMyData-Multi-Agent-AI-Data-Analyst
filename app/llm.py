from urllib.parse import urlsplit
from dotenv import load_dotenv
from app.providers import active, ENDPOINTS, resolve
from app.runtime import settings, Meter

load_dotenv()
PROVIDER = settings.llm_provider
MODEL_NAME = settings.llm_model


def get_llm(temperature: float = 0.1):
    selection = active.get()
    provider = selection.provider if selection else PROVIDER
    model = (
        selection.model
        if selection
        else (MODEL_NAME if provider == "ollama" else resolve(provider, {}).model)
    )
    endpoint = urlsplit(settings.ollama_base_url)
    if (
        provider == "ollama"
        and (selection or not settings.allow_remote_model)
        and (
            endpoint.hostname
            not in {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
            or endpoint.scheme not in {"http", "https"}
            or endpoint.username
            or "cloud" in model.lower()
        )
    ):
        raise ValueError("Remote models require explicit opt-in")
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        llm = ChatOllama(
            base_url=settings.ollama_base_url,
            client_kwargs={
                "timeout": 90,
                "trust_env": False,
                "follow_redirects": False,
            },
            model=model,
            temperature=temperature,
        )
    elif provider in ENDPOINTS:
        if selection is None and not settings.allow_remote_model:
            raise ValueError("Remote models require explicit opt-in")
        key = selection.key if selection else resolve(provider, {}).key
        if not key:
            raise ValueError("Missing provider credential")
        from langchain_openai import ChatOpenAI
        import httpx

        llm = ChatOpenAI(
            api_key=key,
            base_url=ENDPOINTS[provider],
            model=model,
            timeout=90,
            max_retries=1,
            temperature=temperature,
            use_responses_api=False,
            http_client=httpx.Client(trust_env=False, follow_redirects=False),
        )
    else:
        raise ValueError("Unsupported model provider")

    # Single wiring point for observability — every agent calls get_llm(),
    # so attaching the Langfuse callback here (if configured) covers every
    # LLM call project-wide without touching each agent file. No-op if
    # Langfuse isn't configured (see app/observability.py).
    from app.observability import get_langfuse_handler

    handler = (
        get_langfuse_handler()
        if settings.allow_external_tracing and selection is None
        else None
    )
    return llm.with_config(callbacks=[Meter()] + ([handler] if handler else []))
