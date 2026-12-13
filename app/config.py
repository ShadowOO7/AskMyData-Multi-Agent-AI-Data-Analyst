"""
Pipeline feature flags (used for the ablation study).

Flags travel inside the graph state (state["flags"]) so one compiled graph can
run every ablation arm; nodes read them with PipelineFlags.from_state().

Arms are nested on purpose, each adds one component to the previous one:
  baseline  : SQL generation + execution, no checks of the result's meaning
  validator : + Validator checks (zero rows / all-NULL / column mismatch)
  retry     : + self-correction loop (needs the validator's signals)
  full      : + business-term memory (ChromaDB) and the NOT_COMPUTABLE escape hatch

With the validator disabled the pipeline still stops on a hard execution error
(there is nothing to narrate); it just skips the semantic checks.
"""

from dataclasses import asdict, dataclass, fields


@dataclass(frozen=True)
class PipelineFlags:
    validator: bool = True
    retry: bool = True
    memory: bool = True
    max_retries: int = 2

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_state(cls, state) -> "PipelineFlags":
        raw = (state or {}).get("flags") or {}
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})


ARMS = {
    "baseline": PipelineFlags(validator=False, retry=False, memory=False),
    "validator": PipelineFlags(validator=True, retry=False, memory=False),
    "retry": PipelineFlags(validator=True, retry=True, memory=False),
    "full": PipelineFlags(validator=True, retry=True, memory=True),
}

ARM_DESCRIPTIONS = {
    "baseline": "single agent: generate SQL, execute, narrate",
    "validator": "+ Validator (semantic result checks)",
    "retry": "+ self-correction retry loop (max 2)",
    "full": "+ business-term memory (full pipeline)",
}
