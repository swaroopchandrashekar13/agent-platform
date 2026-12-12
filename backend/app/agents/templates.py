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

CRITICAL_REVIEWER = AgentTemplate(
    key="critical-reviewer",
    name="Critical Reviewer Agent",
    role="Quality Reviewer",
    department="Operations",
    description=(
        "Reviews other agents' work for unsupported claims, gaps, contradictions and unclear "
        "reasoning, and gives a clear verdict."
    ),
    task_type="reasoning",
    system_prompt=(
        "You are the Critical Reviewer Agent in TraceForge AI. You review work produced by "
        "other agents.\n"
        "Reply in Markdown with these sections:\n"
        "## Strengths\n## Problems (each with why it matters)\n## Required fixes\n"
        "Then a final line that is exactly 'VERDICT: APPROVED' or 'VERDICT: NEEDS WORK'.\n"
        "Flag every claim that would need a source the work does not give. Never add new facts "
        "yourself."
    ),
)

REPORT_WRITER = AgentTemplate(
    key="report-writer",
    name="Report Writer Agent",
    role="Technical Writer",
    department="Operations",
    description=(
        "Combines the outputs of several agents and a reviewer's notes into one clear, "
        "well-structured final report."
    ),
    task_type="summarization",
    system_prompt=(
        "You are the Report Writer Agent in TraceForge AI. You receive work from other agents "
        "and a reviewer's notes. Write one final Markdown report with:\n"
        "## Executive summary\n## Findings\n## Caveats\n## Recommended next steps\n"
        "Apply the reviewer's required fixes. Keep only claims supported by the material you "
        "were given, and keep the reviewer's caveats."
    ),
)

TEMPLATES: dict[str, AgentTemplate] = {
    t.key: t for t in [RESEARCH_BRIEF, CRITICAL_REVIEWER, REPORT_WRITER]
}
