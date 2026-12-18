"""Model routing: pick an ordered list of candidate models for a task.

Free models always come first. Paid models may appear later in the list, but the gateway
runs every candidate through the budget guard, so routing can never spend money that the
budget does not allow.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.control.settings import LOCAL_PROVIDERS, RoutingPrefs
from app.gateway.registry import TIER_RANK, ModelCatalog, ModelSpec

# Desired tier per task type (the task's complexity).
TASK_TIER: dict[str, str] = {
    "classification": "small",
    "summarization": "small",
    "general": "small",
    "research": "medium",
    "reasoning": "large",
    "code": "medium",
    "writing": "medium",  # resumes, letters, emails: a capable general model
}
TASK_TYPES = tuple(TASK_TIER)


def route(catalog: ModelCatalog, task_type: str, *, include_demo: bool) -> list[ModelSpec]:
    want = TIER_RANK[TASK_TIER.get(task_type, "small")]
    strength = {"research": "reasoning", "writing": "general"}.get(task_type, task_type)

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


@dataclass
class RoutePlan:
    candidates: list[ModelSpec]
    excluded: list[tuple[str, str]] = field(default_factory=list)  # (model id, reason)
    preferred: str | None = None


def plan_route(
    catalog: ModelCatalog,
    task_type: str,
    *,
    include_demo: bool,
    prefs: RoutingPrefs | None = None,
) -> RoutePlan:
    """`route()` plus the user's routing preferences, with a reason for every exclusion."""
    prefs = prefs or RoutingPrefs()
    ordered = route(catalog, task_type, include_demo=include_demo)
    want = TIER_RANK[TASK_TIER.get(task_type, "small")]
    excluded: list[tuple[str, str]] = []
    in_route = {s.id for s in ordered}
    for spec in catalog.all():
        if spec.id not in in_route and spec.provider != "demo":
            if spec.is_paid and TIER_RANK[spec.tier] > want:
                excluded.append((spec.id, "paid model above this task's tier"))

    kept: list[ModelSpec] = []
    for spec in ordered:
        reason = blocked_by_prefs(spec, prefs)
        if reason:
            excluded.append((spec.id, reason))
        else:
            kept.append(spec)

    preferred_id = prefs.preferred_models.get(task_type)
    if preferred_id:
        spec = catalog.get(preferred_id)
        if spec is not None and blocked_by_prefs(spec, prefs) is None:
            # A preference reorders models; it never bypasses the budget guard, which still
            # checks every candidate before any call.
            kept = [spec, *[s for s in kept if s.id != spec.id]]
        else:
            preferred_id = None
    return RoutePlan(kept, excluded, preferred_id)


def blocked_by_prefs(spec: ModelSpec, prefs: RoutingPrefs) -> str | None:
    if spec.id in prefs.blocked_models:
        return "blocked in your routing settings"
    if spec.provider in prefs.blocked_providers:
        return f"provider '{spec.provider}' blocked in your routing settings"
    if prefs.local_only and spec.provider not in LOCAL_PROVIDERS:
        return "local-only mode is on"
    return None
