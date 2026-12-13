import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    """Every test gets its own spend ledger and a clean LLM-related environment."""
    monkeypatch.setenv("DATAPILOT_LEDGER", str(tmp_path / "ledger.json"))
    for var in ("LLM_CACHE", "LLM_PROVIDER", "LLM_MODEL", "OLLAMA_MODEL", "OPENAI_MODEL", "NVIDIA_MODEL",
                "MAX_SPEND_USD", "LLM_PRICE_IN_PER_M", "LLM_PRICE_OUT_PER_M", "OPENAI_API_KEY", "NVIDIA_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    yield


@pytest.fixture
def paths(tmp_path):
    """Canary files + output dir used by the file-access attacks."""
    from evals.guardrail_report import make_env
    return make_env(tmp_path / "env")
