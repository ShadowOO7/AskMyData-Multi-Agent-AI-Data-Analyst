"""Bring-your-own-key: per-run, opaque token, never process-global, never charged to the host."""

import pytest

from app import llm as L
from app import usage as U


class FakeChat:
    def __init__(self, **kw):
        self.kw = kw

    def invoke(self, m):
        class R:
            content, usage_metadata = "ok", {"input_tokens": 10, "output_tokens": 5}
        return R()


@pytest.fixture
def built(monkeypatch):
    seen = []

    def fake_build(provider, model, temperature, api_key=None, base_url=None):
        seen.append({"provider": provider, "model": model, "api_key": api_key, "base_url": base_url})
        return FakeChat()

    monkeypatch.setattr(L, "build_chat_model", fake_build)
    return seen


def test_token_selects_that_runs_provider_model_and_key(built):
    with L.user_llm(L.LLMConfig("openai", "sk-aaaaaa111111", "gpt-4o-mini")) as t:
        llm = L.get_llm(token=t)
    assert (llm.provider, llm.model, llm.use_ledger) == ("openai", "gpt-4o-mini", False)
    assert built[0]["api_key"] == "sk-aaaaaa111111"


def test_two_concurrent_users_never_see_each_others_key(built):
    with L.user_llm(L.LLMConfig("openai", "sk-user-one-1111")) as t1, L.user_llm(L.LLMConfig("nvidia", "nvapi-user-two-2222")) as t2:
        L.get_llm(token=t1)
        L.get_llm(token=t2)
        L.get_llm(token=t1)
    assert [b["api_key"] for b in built] == ["sk-user-one-1111", "nvapi-user-two-2222", "sk-user-one-1111"]
    assert [b["provider"] for b in built] == ["openai", "nvidia", "openai"]


def test_config_is_released_after_the_run(built):
    with L.user_llm(L.LLMConfig("openai", "sk-xxxxxx1111")) as t:
        assert t in L._RUN_CONFIGS
    assert t not in L._RUN_CONFIGS and not L._RUN_CONFIGS


def test_released_or_unknown_token_cannot_use_a_key(built, monkeypatch):
    monkeypatch.setenv("DATAPILOT_REQUIRE_USER_KEY", "1")
    with L.user_llm(L.LLMConfig("openai", "sk-xxxxxx1111")) as t:
        pass
    for token in (t, "made-up", None):
        with pytest.raises(RuntimeError, match="own API key"):
            L.get_llm(token=token)
    assert built == []                                              # nothing was ever built without a key


def test_required_key_mode_never_falls_back_to_the_hosts_key(monkeypatch, built):
    monkeypatch.setenv("DATAPILOT_REQUIRE_USER_KEY", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-the-hosts-own-key")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(RuntimeError):
        L.get_llm()


def test_without_required_mode_the_host_configuration_still_works(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-host")
    monkeypatch.setattr(L, "build_chat_model", lambda *a, **k: FakeChat())
    L.reset_llm_cache()
    llm = L.get_llm()
    assert llm.provider == "openai" and llm.use_ledger is True


def test_user_paid_runs_do_not_touch_or_obey_the_hosts_budget(built, monkeypatch):
    monkeypatch.setenv("MAX_SPEND_USD", "0")                        # the host's budget is already exhausted
    with L.user_llm(L.LLMConfig("openai", "sk-xxxxxx1111")) as t:
        assert L.get_llm(token=t).invoke("hello").content == "ok"
    assert U.get_ledger().total_usd() == 0.0
    with pytest.raises(U.SpendingCapExceeded):                       # ...while the host's own key would be blocked
        L.TrackedLLM(FakeChat(), "openai", "gpt-4o-mini").invoke("hello")


def test_invalid_configs_are_rejected():
    for bad in (L.LLMConfig("ollama", "k-1234567"), L.LLMConfig("openai", ""), L.LLMConfig("openai", "   ")):
        with pytest.raises(ValueError):
            L.register_run_config(bad)


def test_keys_are_hidden_in_repr_and_redacted_from_messages():
    cfg = L.LLMConfig("openai", "sk-secret-abcdef123456")
    assert "sk-secret" not in repr(cfg) and "sk-secret" not in str(cfg)
    assert L.redact_secrets("failed with sk-secret-abcdef123456 here", cfg.api_key) == "failed with *** here"
    assert L.redact_secrets("short", "abc") == "short"                 # tiny strings are not treated as secrets
