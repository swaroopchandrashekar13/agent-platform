"""Unit tests for workflow definitions, verification and the rule-based planner."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.models import Agent
from app.orchestrator.definition import StepCondition, WorkflowDefinition, WorkflowStep
from app.orchestrator.engine import verify_output
from app.orchestrator.planner import PlanningError, _extract_json, rules_plan

A = uuid.uuid4()


def step(key, *deps, **kw):
    return {"key": key, "title": key, "agent_id": str(A), "depends_on": list(deps), **kw}


def test_topological_order_and_leaves():
    d = WorkflowDefinition.model_validate(
        {"steps": [step("c", "a", "b"), step("a"), step("b", "a"), step("d", "a")]}
    )
    assert d.topological_order() == ["a", "b", "d", "c"]
    assert sorted(d.leaves()) == ["c", "d"]
    assert d.dependents("a") == ["c", "b", "d"]


@pytest.mark.parametrize(
    "steps",
    [
        [step("a", "a")],
        [step("a", "b"), step("b", "c"), step("c", "a")],
        [step("consolidate")],
        [step("a", run_if={"step": "b", "output_contains": "x"}), step("b")],
    ],
)
def test_invalid_definitions(steps):
    with pytest.raises(ValidationError):
        WorkflowDefinition.model_validate({"steps": steps})


def test_condition_needs_exactly_one_test():
    with pytest.raises(ValidationError):
        StepCondition(step="a")
    assert StepCondition(step="a", output_contains="ok").holds("All OK")
    assert StepCondition(step="a", output_not_contains="fail").holds("passed")
    assert not StepCondition(step="a", output_not_contains="fail").holds("FAILED")


def test_verification():
    s = WorkflowStep(key="w", title="w", agent_id=A, required_sections=["## Summary"])
    assert verify_output(s, "## Summary\nfine", is_demo=False).ok
    bad = verify_output(s, "no headings", is_demo=False)
    assert not bad.ok and "## Summary" in bad.feedback
    assert verify_output(s, "[DEMO OUTPUT] text", is_demo=True).ok
    assert not verify_output(s, "   ", is_demo=True).ok


def _agent(name, role, desc=""):
    return Agent(id=uuid.uuid4(), name=name, role=role, description=desc, department="X")


def test_rules_planner_stages_parallel_and_sequential():
    agents = [
        _agent("Job Research Agent", "Job researcher", "finds AI engineering jobs"),
        _agent("Company Research Agent", "Company researcher", "researches companies and jobs"),
        _agent("Resume Agent", "Resume writer", "tailors resumes to jobs"),
        _agent("Reviewer", "Quality reviewer", "reviews jobs work"),
        _agent("Chef", "Cook", "bakes bread"),
    ]
    plan = rules_plan("Find AI engineering jobs and tailor my resume", agents)
    steps = plan.definition.steps
    names = {s.key: s for s in steps}
    assert "chef" not in names
    research = [s.key for s in steps if not s.depends_on]
    assert set(research) == {"job_research", "company_research"}  # parallel first stage
    assert names["resume"].depends_on == research
    assert names["reviewer"].depends_on == ["resume"]
    with pytest.raises(PlanningError):
        rules_plan("knit a scarf", agents)


def test_extract_json():
    assert _extract_json('noise {"a": 1} tail') == {"a": 1}
    assert _extract_json('```json\n{"b": [1]}\n```') == {"b": [1]}
    with pytest.raises(ValueError):
        _extract_json("no json here")
