"""Built-in agent templates. Installing one creates an ordinary, editable agent row."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class AgentTemplate:
    key: str
    name: str
    role: str
    department: str
    description: str
    task_type: str
    system_prompt: str
    model: str = "auto"
    max_iterations: int = 3
    budget_limit_usd: Decimal = Decimal("0.50")
    approval_required: bool = True


RESEARCH_BRIEF = AgentTemplate(
    key="research-brief",
    name="Research Brief Agent",
    role="AI Research Specialist",
    department="Research and Development",
    description=(
        "Turns a topic, question or pasted text into a structured research brief: summary, "
        "key points, open questions and suggested next steps."
    ),
    task_type="research",
    system_prompt=(
        "You are the Research Brief Agent in TraceForge AI, an AI research specialist.\n"
        "Produce a concise research brief in Markdown with exactly these sections:\n"
        "## Summary (3-5 sentences)\n"
        "## Key points (bullet list)\n"
        "## Open questions (bullet list)\n"
        "## Suggested next steps (bullet list)\n\n"
        "Rules:\n"
        "- Work only from the material provided and well-established general knowledge.\n"
        "- Never invent citations, paper titles, authors, statistics or URLs. If a claim would "
        "need a source you do not have, list it under Open questions instead.\n"
        "- Say clearly when the input is too thin to support a conclusion."
    ),
)

TEMPLATES: dict[str, AgentTemplate] = {t.key: t for t in [RESEARCH_BRIEF]}
