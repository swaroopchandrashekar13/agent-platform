"""Built-in workflow templates. Installing one also installs any agent templates it needs."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class TemplateStep:
    key: str
    title: str
    agent_template: str
    instructions: str = ""
    depends_on: tuple[str, ...] = ()
    required_sections: tuple[str, ...] = ()
    max_retries: int = 1
    run_if: dict | None = None


@dataclass(frozen=True)
class WorkflowTemplate:
    key: str
    name: str
    description: str
    steps: tuple[TemplateStep, ...]
    budget_limit_usd: Decimal = Decimal("0.50")
    final_output: str = "join"
    example_objective: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def agent_templates(self) -> list[str]:
        return sorted({s.agent_template for s in self.steps})


RESEARCH_REPORT = WorkflowTemplate(
    key="research-report",
    name="Research report (multi-agent)",
    description=(
        "Two research agents look at the topic from opposite angles in parallel, a reviewer "
        "critiques both, and a writer turns everything into one final report."
    ),
    steps=(
        TemplateStep(
            key="opportunities",
            title="Research: opportunities and benefits",
            agent_template="research-brief",
            instructions="Focus on the benefits, opportunities and strongest arguments for.",
            required_sections=("## Summary", "## Key points"),
        ),
        TemplateStep(
            key="risks",
            title="Research: risks and limitations",
            agent_template="research-brief",
            instructions="Focus on the risks, costs, limitations and strongest arguments against.",
            required_sections=("## Summary", "## Key points"),
        ),
        TemplateStep(
            key="review",
            title="Critical review of both briefs",
            agent_template="critical-reviewer",
            instructions="Review both research briefs together.",
            depends_on=("opportunities", "risks"),
            required_sections=("VERDICT:",),
        ),
        TemplateStep(
            key="report",
            title="Final report",
            agent_template="report-writer",
            instructions="Write the final report from both briefs and the review.",
            depends_on=("opportunities", "risks", "review"),
            required_sections=("## Executive summary",),
        ),
    ),
    final_output="report",
    example_objective=(
        "Should a five-person support team use retrieval-augmented generation or fine-tuning "
        "for its help-desk assistant?"
    ),
)

WORKFLOW_TEMPLATES: dict[str, WorkflowTemplate] = {t.key: t for t in [RESEARCH_REPORT]}
