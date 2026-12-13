import json

import pytest

from app import llm as L
from app import usage as U


class Msg:
    def __init__(self, content, i=1000, o=500):
        self.content, self.usage_metadata = content, {"input_tokens": i, "output_tokens": o}


class Fake:
    def __init__(self, reply="SELECT 1"):
        self.calls, self.reply, self.seen = 0, reply, []

    def invoke(self, messages):
        self.calls += 1
        self.seen.append(messages)
        return Msg(self.reply)


def test_cost_math_and_unknown_model_is_priced_high():
    assert U.cost_usd("openai", "gpt-4o-mini", 1_000_000, 1_000_000) == pytest.approx(0.75)
    assert U.cost_usd("ollama", "llama3.2:3b", 10**6, 10**6) == 0.0
    assert U.cost_usd("openai", "some-new-model", 1_000_000, 0) == pytest.approx(5.0)     # cap errs on the safe side


def test_price_env_override(monkeypatch):
    monkeypatch.setenv("LLM_PRICE_IN_PER_M", "1")
    monkeypatch.setenv("LLM_PRICE_OUT_PER_M", "2")
    assert U.cost_usd("nvidia", "x", 1_000_000, 1_000_000) == pytest.approx(3.0)


def test_spending_cap_blocks_the_call_after_the_cap_is_reached(monkeypatch):
    monkeypatch.setenv("MAX_SPEND_USD", "0.001")
    fake = Fake()
    t = L.TrackedLLM(fake, "openai", "gpt-4o-mini")
    for _ in range(3):                                        # $0.00045 each: 0.00045, 0.0009, 0.00135
        t.invoke("p")
    with pytest.raises(U.SpendingCapExceeded):
        t.invoke("p")
    assert fake.calls == 3                                    # the 4th paid call never happened
    assert U.get_ledger().total_usd() == pytest.approx(0.00135)


def test_ledger_persists_across_instances(tmp_path):
    a = U.Ledger(tmp_path / "l.json")
    a.add("openai", 0.5, 10, 5)
    assert U.Ledger(tmp_path / "l.json").total_usd() == pytest.approx(0.5)
    with pytest.raises(U.SpendingCapExceeded):
        U.Ledger(tmp_path / "l.json").check_cap(0.4)


def test_meter_accumulates_per_run():
    U.METER.reset()
    t = L.TrackedLLM(Fake(), "openai", "gpt-4o-mini")
    t.invoke("a")
    t.invoke("b")
    s = U.METER.snapshot()
    assert s["calls"] == 2 and s["input_tokens"] == 2000 and s["output_tokens"] == 1000 and s["cost_usd"] == pytest.approx(0.0009)


def test_think_blocks_and_list_content_are_cleaned():
    assert L._clean_text("<think>reasoning\nmore</think>SELECT 1") == "SELECT 1"
    assert L._clean_text("</think>\nSELECT 2") == "SELECT 2"
    assert L._clean_text([{"type": "text", "text": "SELECT "}, {"type": "text", "text": "3"}]) == "SELECT 3"


def test_missing_usage_is_estimated():
    class NoUsage:
        content = "x" * 40
        usage_metadata = None
        response_metadata = {}

        def invoke(self, m):
            return self

    r = L.TrackedLLM(NoUsage(), "openai", "gpt-4o-mini").invoke("y" * 80)
    assert r.input_tokens == 20 and r.output_tokens == 10


def test_system_prompt_is_sent_when_configured():
    fake = Fake()
    L.TrackedLLM(fake, "nvidia", "m", system_prompt="detailed thinking off").invoke("q")
    assert fake.seen[0] == [("system", "detailed thinking off"), ("human", "q")]


def test_replay_cache_is_paired_across_arms_but_independent_across_repeats(tmp_path):
    cache = L.LLMCache(tmp_path / "c.jsonl")
    fake = Fake()
    t = L.TrackedLLM(fake, "openai", "gpt-4o-mini", cache=cache)
    L.set_repeat(0)
    r1, r2 = t.invoke("same prompt"), t.invoke("same prompt")
    assert (r1.cached, r2.cached, fake.calls) == (False, True, 1)
    L.set_repeat(1)
    assert t.invoke("same prompt").cached is False and fake.calls == 2
    L.set_repeat(0)
    fresh = L.TrackedLLM(Fake(), "openai", "gpt-4o-mini", cache=L.LLMCache(tmp_path / "c.jsonl"))     # survives a restart
    assert fresh.invoke("same prompt").cached is True
    assert json.loads((tmp_path / "c.jsonl").read_text().splitlines()[0])["content"] == "SELECT 1"


def test_cached_calls_do_not_spend(monkeypatch, tmp_path):
    cache = L.LLMCache(tmp_path / "c.jsonl")
    t = L.TrackedLLM(Fake(), "openai", "gpt-4o-mini", cache=cache)
    L.set_repeat(0)
    t.invoke("p")
    spent = U.get_ledger().total_usd()
    t.invoke("p")
    assert U.get_ledger().total_usd() == spent


def test_provider_and_model_selection(monkeypatch):
    assert L.current_provider() == "ollama" and L.current_model() == "llama3.2:3b"
    monkeypatch.setenv("LLM_MODEL", "qwen2.5:3b")
    assert L.current_model("ollama") == "qwen2.5:3b"
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    assert L.current_model() == "gpt-4o-mini"                 # a leftover LLM_MODEL must not leak into the API providers
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    assert L.current_model() == L.NVIDIA_DEFAULT_MODEL
    monkeypatch.setenv("LLM_PROVIDER", "bogus")
    with pytest.raises(ValueError):
        L.current_provider()


def test_missing_api_keys_fail_loudly():
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        L.build_chat_model("openai", "gpt-4o-mini", 0.0)
    with pytest.raises(RuntimeError, match="NVIDIA_API_KEY"):
        L.build_chat_model("nvidia", "m", 0.0)


def test_nvidia_uses_the_openai_compatible_endpoint(monkeypatch):
    pytest.importorskip("langchain_openai")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    chat = L.build_chat_model("nvidia", "nvidia/some-model", 0.0)
    base = str(getattr(chat, "openai_api_base", None) or getattr(chat, "base_url", ""))
    assert "integrate.api.nvidia.com" in base and chat.temperature == 0
    monkeypatch.setenv("NVIDIA_BASE_URL", "https://example.test/v1")
    assert "example.test" in str(getattr(L.build_chat_model("nvidia", "m", 0.0), "openai_api_base", ""))
