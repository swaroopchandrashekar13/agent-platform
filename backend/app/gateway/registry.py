"""Model catalog: which models exist, who serves them and what they cost.

Prices are USD per million tokens. Paid prices are list prices as of 2026-11 and MUST be
checked against the provider's pricing page before enabling paid calls; operators can
override or extend the catalog with TRACEFORGE_MODEL_CATALOG_PATH (JSON list of entries).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Literal

Tier = Literal["small", "medium", "large"]
TIER_RANK: dict[str, int] = {"small": 0, "medium": 1, "large": 2}


@dataclass(frozen=True)
class ModelSpec:
    id: str  # "<provider>/<provider_model>" - the id agents reference
    provider: str
    provider_model: str
    display_name: str
    tier: Tier
    input_per_mtok: Decimal = Decimal("0")
    output_per_mtok: Decimal = Decimal("0")
    strengths: frozenset[str] = field(default_factory=lambda: frozenset({"general"}))
    context_window: int = 8192

    @property
    def is_paid(self) -> bool:
        return self.input_per_mtok > 0 or self.output_per_mtok > 0

    def cost(self, prompt_tokens: int, completion_tokens: int) -> Decimal:
        million = Decimal(1_000_000)
        return (
            Decimal(prompt_tokens) * self.input_per_mtok / million
            + Decimal(completion_tokens) * self.output_per_mtok / million
        ).quantize(Decimal("0.000001"))


def _m(
    id: str,
    display: str,
    tier: Tier,
    inp: str = "0",
    out: str = "0",
    strengths: tuple[str, ...] = ("general",),
    ctx: int = 8192,
) -> ModelSpec:
    provider, provider_model = id.split("/", 1)
    return ModelSpec(
        id=id,
        provider=provider,
        provider_model=provider_model,
        display_name=display,
        tier=tier,
        input_per_mtok=Decimal(inp),
        output_per_mtok=Decimal(out),
        strengths=frozenset(strengths),
        context_window=ctx,
    )


DEFAULT_CATALOG: list[ModelSpec] = [
    # Free / local
    _m("demo/offline", "Demo provider (no AI model)", "small", strengths=("general",)),
    _m(
        "ollama/llama3.2",
        "Llama 3.2 3B (local)",
        "small",
        strengths=("general", "classification", "summarization"),
        ctx=128_000,
    ),
    _m(
        "ollama/llama3.1:8b",
        "Llama 3.1 8B (local)",
        "medium",
        strengths=("general", "summarization", "reasoning"),
        ctx=128_000,
    ),
    _m(
        "ollama/qwen2.5-coder:7b",
        "Qwen2.5 Coder 7B (local)",
        "medium",
        strengths=("code",),
        ctx=32_000,
    ),
    # Paid - disabled unless paid calls are explicitly enabled and within budget.
    _m(
        "anthropic/claude-haiku-5-5",
        "Claude Haiku 5.5",
        "small",
        "0.10",
        "0.50",
        strengths=("general", "classification", "summarization"),
        ctx=1_000_000,
    ),
    _m(
        "anthropic/claude-sonnet-5-5",
        "Claude Sonnet 5.5",
        "medium",
        "2.00",
        "10.00",
        strengths=("general", "summarization", "reasoning", "code"),
        ctx=1_000_000,
    ),
    _m(
        "anthropic/claude-opus-5-5",
        "Claude Opus 5.5",
        "large",
        "4.00",
        "20.00",
        strengths=("general", "reasoning", "code"),
        ctx=1_000_000,
    ),
]


class ModelCatalog:
    def __init__(self, specs: list[ModelSpec]) -> None:
        self._specs = {s.id: s for s in specs}

    @classmethod
    def load(cls, extra_path: str | None = None) -> ModelCatalog:
        specs = list(DEFAULT_CATALOG)
        if extra_path:
            for entry in json.loads(Path(extra_path).read_text()):
                specs = [s for s in specs if s.id != entry["id"]]
                specs.append(
                    _m(
                        entry["id"],
                        entry.get("display_name", entry["id"]),
                        entry.get("tier", "medium"),
                        str(entry.get("input_per_mtok", "0")),
                        str(entry.get("output_per_mtok", "0")),
                        tuple(entry.get("strengths", ["general"])),
                        int(entry.get("context_window", 8192)),
                    )
                )
        return cls(specs)

    def get(self, model_id: str) -> ModelSpec | None:
        return self._specs.get(model_id)

    def all(self) -> list[ModelSpec]:
        return list(self._specs.values())
