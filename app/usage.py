"""
Token / cost accounting and the spending cap.

  METER   : per-run accumulator. The eval harness resets it before each question and
            reads it afterwards (tokens, USD, LLM time).
  Ledger  : cumulative USD per provider in a small JSON file. Every REAL (non-cached)
            call is checked against MAX_SPEND_USD first, so a runaway eval or a public
            demo cannot keep spending. Cap default is $2.00. It is a SOFT cap: it is
            checked before each call, so spend can overshoot by at most one call.

Prices are USD per 1M tokens and are YOUR responsibility to keep current; override with
LLM_PRICE_IN_PER_M / LLM_PRICE_OUT_PER_M. An OpenAI model missing from the table is
priced at a deliberately HIGH default so the cap errs on the safe side.

Stdlib only.
"""

from __future__ import annotations

import json
import threading
from functools import wraps

_lock=threading.RLock()
def serialized(fn):
    @wraps(fn)
    def call(*a,**kw):
        with _lock:return fn(*a,**kw)
    return call
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_CAP_USD = 2.00
_UNKNOWN_OPENAI_PRICE = (5.00, 15.00)

PRICES = {   # (provider, model) -> (input $/1M, output $/1M). Verify against the provider's pricing page.
    ("openai", "gpt-4o-mini"): (0.15, 0.60),
    ("openai", "gpt-4o"): (2.50, 10.00),
    ("openai", "gpt-4.1-mini"): (0.40, 1.60),
    ("openai", "gpt-4.1-nano"): (0.10, 0.40),
}


class SpendingCapExceeded(RuntimeError):
    pass


@dataclass
class RunMeter:
    calls: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0            # includes replayed cost for cached calls (what the call WOULD cost)
    llm_time_actual_s: float = 0.0   # wall time actually spent waiting on LLMs in this run
    llm_time_original_s: float = 0.0 # time those calls originally took (differs when replayed from cache)

    def reset(self) -> None:
        self.__init__()

    def add(self, *, input_tokens, output_tokens, cost_usd, actual_s, original_s, cached) -> None:
        self.calls += 1
        self.cache_hits += int(cached)
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.cost_usd += cost_usd
        self.llm_time_actual_s += actual_s
        self.llm_time_original_s += original_s

    def snapshot(self) -> dict:
        return asdict(self)


METER = RunMeter()


def price_per_million(provider: str, model: str) -> tuple[float, float]:
    env_in, env_out = os.environ.get("LLM_PRICE_IN_PER_M"), os.environ.get("LLM_PRICE_OUT_PER_M")
    if env_in is not None and env_out is not None:
        return float(env_in), float(env_out)
    if provider == "openai":
        return PRICES.get((provider, model), _UNKNOWN_OPENAI_PRICE)
    return PRICES.get((provider, model), (0.0, 0.0))   # ollama is local; nvidia defaults to free-tier credits


def cost_usd(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
    p_in, p_out = price_per_million(provider, model)
    return (input_tokens * p_in + output_tokens * p_out) / 1_000_000


def spending_cap_usd() -> float:
    return float(os.environ.get("MAX_SPEND_USD", DEFAULT_CAP_USD))


def _default_ledger_path() -> Path:
    return Path(os.environ.get("DATAPILOT_LEDGER") or Path(__file__).resolve().parent.parent / "outputs" / "spend_ledger.json")


class Ledger:
    def __init__(self, path=None):
        self.path = Path(path) if path else _default_ledger_path()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def total_usd(self) -> float:
        return sum(v.get("usd", 0.0) for v in self._load().values())

    @serialized
    def add(self, provider: str, usd: float, input_tokens: int, output_tokens: int) -> None:
        data = self._load()
        row = data.setdefault(provider, {"usd": 0.0, "input_tokens": 0, "output_tokens": 0, "calls": 0})
        row["usd"] += usd
        row["input_tokens"] += input_tokens
        row["output_tokens"] += output_tokens
        row["calls"] += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, self.path)

    def check_cap(self, cap: float | None = None) -> None:
        cap = spending_cap_usd() if cap is None else cap
        total = self.total_usd()
        if total >= cap:
            raise SpendingCapExceeded(
                f"Spending cap reached: ${total:.4f} spent >= MAX_SPEND_USD=${cap:.2f} "
                f"(ledger: {self.path}). Raise MAX_SPEND_USD or delete the ledger to continue."
            )


_LEDGER: Ledger | None = None


def get_ledger() -> Ledger:
    global _LEDGER
    if _LEDGER is None or str(_LEDGER.path) != str(_default_ledger_path()):
        _LEDGER = Ledger()
    return _LEDGER
