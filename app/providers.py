"""Resolve provider-specific settings without storing credentials in graph state."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import os

DEFAULTS = {
    "ollama": "llama3.2:3b",
    "openai": "gpt-4o-mini",
    "nvidia": "nvidia/nemotron-3.5-lightning-30b-a3b",
}
ENDPOINTS = {
    "openai": "https://api.openai.com/v1",
    "nvidia": "https://integrate.api.nvidia.com/v1",
}


@dataclass(frozen=True)
class Selection:
    provider: str
    model: str
    key: str = field(default="", repr=False)

    personal: bool = False


active = ContextVar("selected_provider", default=None)


@contextmanager
def using(selection):
    token = active.set(selection)
    try:
        yield
    finally:
        active.reset(token)


def resolve(provider, store):
    section = store.get(provider, {})
    shared = store.get("llm", {})
    configured = str(
        store.get("LLM_PROVIDER")
        or shared.get("provider")
        or os.getenv("LLM_PROVIDER", "ollama")
    ).lower()

    def lookup(name):
        label = provider.upper() + "_" + name
        value = store.get(label) or section.get(name.lower()) or os.getenv(label)
        if not value and configured == provider:
            value = (
                store.get("LLM_" + name)
                or shared.get(name.lower())
                or os.getenv("LLM_" + name)
            )
        return str(value or "").strip()

    return Selection(
        provider,
        lookup("MODEL") or DEFAULTS[provider],
        lookup("API_KEY") if provider != "ollama" else "",
    )


def secrets_store():
    import streamlit as st
    from streamlit.errors import StreamlitSecretNotFoundError

    try:
        return st.secrets.to_dict()
    except StreamlitSecretNotFoundError:
        return {}


def select_model():
    import streamlit as st

    labels = {
        "ollama": "Ollama · Local",
        "openai": "OpenAI · GPT",
        "nvidia": "NVIDIA · NIM",
    }
    store = secrets_store()
    configured = str(
        store.get("LLM_PROVIDER")
        or store.get("llm", {}).get("provider")
        or os.getenv("LLM_PROVIDER", "ollama")
    ).lower()
    initial = configured if configured in labels else "ollama"
    # A configured hosted app may carry just one provider key.
    if (
        "LLM_PROVIDER" not in store
        and "llm" not in store
        and not os.getenv("LLM_PROVIDER")
    ):
        initial = next((p for p in ENDPOINTS if resolve(p, store).key), "ollama")
    from app.llm import user_key_required

    if user_key_required():
        labels.pop("ollama")
        if initial not in labels:
            initial = "nvidia"
    provider = st.selectbox(
        "Provider",
        list(labels),
        index=list(labels).index(initial),
        format_func=labels.get,
        key="provider",
    )
    saved = resolve(provider, store)
    key = "" if user_key_required() else saved.key
    personal = provider != "ollama" and (
        not key or st.toggle("Use my own API key", key=f"personal_{provider}")
    )
    if personal or provider == "ollama":
        model = st.text_input(
            "Model", value=saved.model, key=f"model_{provider}", max_chars=150
        ).strip()
    else:
        model = saved.model
        st.caption(model)
    if provider != "ollama":
        if personal:
            key = st.text_input(
                f"{labels[provider]} API key",
                type="password",
                key=f"personal_key_{provider}",
            ).strip()
        else:
            st.caption("Using the configured API key.")
        st.caption(
            "Questions and schema go to the selected provider. API charges may apply."
        )
    else:
        st.caption("Uses your local Ollama server. No API key required.")
    return Selection(provider, model, key, personal)
