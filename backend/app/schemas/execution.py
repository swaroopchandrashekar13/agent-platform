from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class ExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    agent_id: uuid.UUID
    workflow_id: uuid.UUID | None
    workflow_run_id: uuid.UUID | None = None
    step_key: str | None = None
    status: str
    input: dict
    output: str | None
    error: str | None
    tool_calls: list
    iterations: int
    model_used: str | None
    provider: str | None
    is_demo_output: bool
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    gateway_trace: list
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
