import pytest
from app.providers import Selection, resolve, using, active, ENDPOINTS
from app.llm import get_llm


@pytest.mark.parametrize("provider", ["openai", "nvidia"])
def test_provider(provider):
    selection = resolve(provider, {provider.upper() + "_API_KEY": "private-test-key"})
    assert "private-test-key" not in repr(selection)
    with using(selection):
        client = get_llm().bound
        assert client.openai_api_base == ENDPOINTS[provider]
        assert client.openai_api_key.get_secret_value() == "private-test-key"
    assert active.get() is None


def test_key_isolation(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    store = {"llm": {"provider": "nvidia", "api_key": "dummy", "model": "selected"}}
    assert resolve("nvidia", store) == Selection("nvidia", "selected", "dummy")
    assert not resolve("openai", store).key
    with using(Selection("openai", "gpt-4o-mini")):
        with pytest.raises(ValueError):
            get_llm()


def test_saved_key_in_ui(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from app import providers

    monkeypatch.delenv("ASKMYDATA_UI_TOKEN", raising=False)
    monkeypatch.setattr(
        providers,
        "secrets_store",
        lambda: {"NVIDIA_API_KEY": "test-token", "LLM_PROVIDER": "nvidia"},
    )
    a = AppTest.from_file("../streamlit_app.py", default_timeout=25).run()
    assert a.selectbox[-1].value == "nvidia"
    assert "test-token" not in str(a)
    a.selectbox[-1].set_value("ollama").run()
    assert a.selectbox[-1].value == "ollama" and not a.exception
