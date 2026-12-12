"""Validated workflow definitions.

A workflow is a directed acyclic graph of steps. Each step is run by one agent. Steps with no
dependency between them run in parallel; a step with several dependencies waits for all of
them. Outputs of dependencies are handed to the next step as agent-to-agent messages.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.gateway.router import TASK_TYPES

STEP_KEY = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
# Placeholders allowed in tool arguments: {objective} and {steps.<key>} (a dependency's output).
PLACEHOLDER = re.compile(r"\{(objective|steps\.([a-z][a-z0-9_]{0,59}))\}")
MAX_STEPS = 50


class StepCondition(BaseModel):
    """Run the step only if a dependency's outcome matches.

    `output_contains` is a case-insensitive substring test on the dependency's output, which
    lets a reviewer step steer a branch (for example "APPROVED" vs "NEEDS WORK").
    """

    step: str
    output_contains: str | None = Field(default=None, max_length=200)
    output_not_contains: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _one_test(self) -> StepCondition:
        if (self.output_contains is None) == (self.output_not_contains is None):
            raise ValueError("Set exactly one of output_contains or output_not_contains")
        return self

    def holds(self, output: str | None) -> bool:
        text = (output or "").lower()
        if self.output_contains is not None:
            return self.output_contains.lower() in text
        return (self.output_not_contains or "").lower() not in text


def placeholders(value: Any) -> set[str]:
    """Step keys referenced by {steps.<key>} anywhere inside a tool-argument value."""
    if isinstance(value, str):
        return {m.group(2) for m in PLACEHOLDER.finditer(value) if m.group(2)}
    if isinstance(value, dict):
        return set().union(*(placeholders(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(placeholders(v) for v in value)) if value else set()
    return set()


def render_args(value: Any, objective: str, outputs: dict[str, str]) -> Any:
    if isinstance(value, str):
        return PLACEHOLDER.sub(
            lambda m: objective if m.group(1) == "objective" else outputs.get(m.group(2), ""),
            value,
        )
    if isinstance(value, dict):
        return {k: render_args(v, objective, outputs) for k, v in value.items()}
    if isinstance(value, list):
        return [render_args(v, objective, outputs) for v in value]
    return value


class WorkflowStep(BaseModel):
    key: str = Field(description="Unique id inside the workflow, e.g. 'research'")
    title: str = Field(min_length=1, max_length=160)
    # "agent": the agent answers with a model call. "tool": the step calls a registered tool
    # on the agent's behalf (the agent must be assigned that tool).
    kind: Literal["agent", "tool"] = "agent"
    agent_id: uuid.UUID
    tool: str | None = Field(default=None, max_length=80)
    tool_args: dict[str, Any] = Field(default_factory=dict)
    # Pause the run after this step until the user approves, edits or asks for a revision.
    requires_approval: bool = False
    instructions: str = Field(
        default="",
        max_length=8000,
        description="What this step must do. The run objective is always included.",
    )
    depends_on: list[str] = Field(default_factory=list)
    task_type: str | None = Field(default=None, description="Overrides the agent's task type")
    max_retries: int = Field(default=1, ge=0, le=3)
    # Deterministic output checks. A failed check is sent back to the agent as feedback.
    required_sections: list[str] = Field(default_factory=list, max_length=10)
    min_output_chars: int = Field(default=1, ge=1, le=20000)
    run_if: StepCondition | None = None

    @field_validator("key")
    @classmethod
    def _key(cls, v: str) -> str:
        if not STEP_KEY.match(v):
            raise ValueError(
                "Step keys use lowercase letters, digits and _ and start with a letter"
            )
        if v == "consolidate":
            raise ValueError("'consolidate' is reserved")
        return v

    @field_validator("task_type")
    @classmethod
    def _task_type(cls, v: str | None) -> str | None:
        if v is not None and v not in TASK_TYPES:
            raise ValueError(f"task_type must be one of {', '.join(TASK_TYPES)}")
        return v

    @model_validator(mode="after")
    def _kind(self) -> WorkflowStep:
        if self.kind == "tool":
            if not self.tool:
                raise ValueError(f"Step '{self.key}' is a tool step and needs a tool name")
            if len(str(self.tool_args)) > 20_000:
                raise ValueError(f"Step '{self.key}': tool_args are too large")
        elif self.tool or self.tool_args:
            raise ValueError(f"Step '{self.key}': only tool steps take tool and tool_args")
        return self


class WorkflowDefinition(BaseModel):
    version: Literal[1] = 1
    steps: list[WorkflowStep] = Field(min_length=1, max_length=MAX_STEPS)
    # "join": the final output is every final step's output under its title.
    # "<step key>": the final output is that step's output.
    final_output: str = "join"

    @model_validator(mode="after")
    def _graph(self) -> WorkflowDefinition:
        keys = [s.key for s in self.steps]
        if len(set(keys)) != len(keys):
            raise ValueError("Step keys must be unique")
        known = set(keys)
        for s in self.steps:
            for d in s.depends_on:
                if d not in known:
                    raise ValueError(f"Step '{s.key}' depends on unknown step '{d}'")
                if d == s.key:
                    raise ValueError(f"Step '{s.key}' depends on itself")
            if s.run_if is not None and s.run_if.step not in s.depends_on:
                raise ValueError(f"Step '{s.key}': run_if.step must be one of its depends_on")
            missing = placeholders(s.tool_args) - set(s.depends_on)
            if missing:
                raise ValueError(
                    f"Step '{s.key}': tool_args use outputs of steps it doesn't depend on: "
                    + ", ".join(sorted(missing))
                )
        self.topological_order()  # raises on cycles
        if self.final_output != "join" and self.final_output not in known:
            raise ValueError("final_output must be 'join' or a step key")
        return self

    def step(self, key: str) -> WorkflowStep:
        return next(s for s in self.steps if s.key == key)

    def topological_order(self) -> list[str]:
        deps = {s.key: set(s.depends_on) for s in self.steps}
        order: list[str] = []
        ready = sorted(k for k, d in deps.items() if not d)
        while ready:
            k = ready.pop(0)
            order.append(k)
            for other, d in deps.items():
                if k in d:
                    d.discard(k)
                    if not d and other not in order and other not in ready:
                        ready.append(other)
        if len(order) != len(self.steps):
            raise ValueError("Workflow steps form a cycle")
        return order

    def dependents(self, key: str) -> list[str]:
        return [s.key for s in self.steps if key in s.depends_on]

    def leaves(self) -> list[str]:
        return [s.key for s in self.steps if not self.dependents(s.key)]

    def agent_ids(self) -> set[uuid.UUID]:
        return {s.agent_id for s in self.steps}

    def tool_names(self) -> set[str]:
        return {s.tool for s in self.steps if s.kind == "tool" and s.tool}
