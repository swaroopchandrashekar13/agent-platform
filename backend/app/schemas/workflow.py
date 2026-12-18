from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.orchestrator.definition import WorkflowDefinition

Budget = Field(default=None, ge=0, le=Decimal("100"))


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=4000)
    definition: WorkflowDefinition
    budget_limit_usd: Decimal = Field(default=Decimal("1.00"), ge=0, le=Decimal("100"))


class WorkflowUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    definition: WorkflowDefinition | None = None
    budget_limit_usd: Decimal | None = Budget


class WorkflowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    definition: dict
    budget_limit_usd: Decimal
    source: str
    objective: str | None
    created_at: datetime
    updated_at: datetime


class WorkflowTemplateOut(BaseModel):
    key: str
    name: str
    description: str
    step_count: int
    agent_templates: list[str]
    example_objective: str


class RunCreate(BaseModel):
    objective: str = Field(min_length=1, max_length=20000)
    budget_limit_usd: Decimal | None = Budget


class RunResume(BaseModel):
    budget_limit_usd: Decimal | None = Budget


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_id: uuid.UUID
    status: str
    objective: str
    output: str | None
    error: str | None
    budget_limit_usd: Decimal
    cost_usd: Decimal
    prompt_tokens: int
    completion_tokens: int
    is_demo_output: bool
    claims: int
    worker_id: str | None
    graph_epoch: int
    cancel_requested: bool
    pause_requested: bool = False
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class StepRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    step_key: str
    agent_id: uuid.UUID | None
    status: str
    attempts: int
    execution_ids: list
    output: str | None
    error: str | None
    verification: dict
    is_demo_output: bool
    cost_usd: Decimal
    started_at: datetime | None
    completed_at: datetime | None


class RunDetailOut(RunOut):
    workflow_name: str
    definition: dict
    steps: list[StepRunOut]
    spent_so_far_usd: Decimal


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    from_step: str | None
    from_agent_id: uuid.UUID | None
    to_step: str | None
    kind: str
    content: str
    created_at: datetime


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    step_key: str | None
    level: str
    event: str
    message: str
    data: dict
    created_at: datetime


class PlanRequest(BaseModel):
    objective: str = Field(min_length=3, max_length=8000)


class PlanOut(BaseModel):
    name: str
    definition: WorkflowDefinition
    source: str
    notes: list[str]


class OrchestrateRequest(BaseModel):
    objective: str = Field(min_length=3, max_length=8000)
    budget_limit_usd: Decimal | None = Budget


class OrchestrateOut(BaseModel):
    workflow: WorkflowOut
    run: RunOut
    plan_source: str
    plan_notes: list[str]
