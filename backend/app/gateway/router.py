"""Model routing: pick an ordered list of candidate models for a task.

Free models always come first. Paid models may appear later in the list, but the gateway
runs every candidate through the budget guard, so routing can never spend money that the
budget does not allow.
"""

from __future__ import annotations

from app.gateway.registry import TIER_RANK, ModelCatalog, ModelSpec

# Desired tier per task type (the task's complexity).
TASK_TIER: dict[str, str] = {
    "classification": "small",
    "summarization": "small",
    "general": "small",
    "research": "medium",
    "reasoning": "large",
    "code": "medium",
}
TASK_TYPES = tuple(TASK_TIER)


def route(catalog: ModelCatalog, task_type: str, *, include_demo: bool) -> list[ModelSpec]:
    want = TIER_RANK[TASK_TIER.get(task_type, "small")]
    strength = {"research": "reasoning"}.get(task_type, task_type)

    def score(spec: ModelSpec) -> tuple:
        # 0 = specialist for this task, 1 = general-purpose, 2 = neither.
        fit = 0 if strength in spec.strengths else 1 if "general" in spec.strengths else 2
        # Prefer: free, best fit, closest tier at-or-above want, then cheaper.
        tier_gap = TIER_RANK[spec.tier] - want
        return (
            spec.is_paid,
            fit,
            tier_gap < 0,
            abs(tier_gap),
            spec.input_per_mtok + spec.output_per_mtok,
        )

    # Auto-routing never escalates to a paid model above the task's tier.
    candidates = [
        s
        for s in catalog.all()
        if s.provider != "demo" and not (s.is_paid and TIER_RANK[s.tier] > want)
    ]
    ordered = sorted(candidates, key=score)
    if include_demo:
        demo = catalog.get("demo/offline")
        if demo:
            ordered.append(demo)  # last resort, clearly labelled output
    return ordered
