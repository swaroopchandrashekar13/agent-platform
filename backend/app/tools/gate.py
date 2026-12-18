"""Tool-call authorisation. Every tool call, from any caller, goes through `ToolGate.call`.

Order of checks: tool exists and is enabled -> nobody stopped the agents -> the agent was
assigned the tool -> arguments validate -> rate limit -> approval (external tools always;
write tools when the agent requires approval) -> run with a timeout. Every attempt, allowed or
not, is recorded as a ToolCall row; denials and side-effecting calls are also audited.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import select

from app.control.notifications import notify
from app.control.settings import load_controls
from app.core import telemetry
from app.core.logging import get_logger
from app.models import Agent, ApprovalKind, ApprovalRequest, ApprovalStatus, ToolCall
from app.security.audit import audit, redact
from app.security.injection import scan
from app.security.ratelimit import RateLimiter
from app.tools.base import Permission, ToolContext, ToolError
from app.tools.registry import ToolRegistry

log = get_logger(__name__)

MAX_STORED_OUTPUT = 50_000


@dataclass
class ToolOutcome:
    status: str  # succeeded | failed | denied | awaiting_approval
    call_id: uuid.UUID
    output: str | None = None
    error: str | None = None
    approval_id: uuid.UUID | None = None
    untrusted: bool = True
    security_flags: list[dict] | None = None


def needs_approval(permission: Permission, agent: Agent | None) -> bool:
    if permission == Permission.external:
        return True
    return permission == Permission.write and bool(agent and agent.approval_required)


class ToolGate:
    def __init__(self, registry: ToolRegistry, limiter: RateLimiter | None = None) -> None:
        self.registry = registry
        self.limiter = limiter or RateLimiter()

    async def call(self, ctx: ToolContext, tool_name: str, raw_args: dict) -> ToolOutcome:
        with telemetry.span(
            "tool.call",
            **{
                "traceforge.tool.name": tool_name,
                "traceforge.agent.id": ctx.agent_id,
                "traceforge.run.id": ctx.run_id,
                "traceforge.step.key": ctx.step_key,
            },
        ) as current:
            outcome = await self._call(ctx, tool_name, raw_args)
            telemetry.set_attributes(current, **{"traceforge.tool.outcome": outcome.status})
            if outcome.status in ("failed", "denied"):
                telemetry.mark_error(current, outcome.status)
            telemetry.record(telemetry.tool_calls, tool=tool_name, outcome=outcome.status)
            return outcome

    async def _call(self, ctx: ToolContext, tool_name: str, raw_args: dict) -> ToolOutcome:
        session = ctx.session
        agent = await session.get(Agent, ctx.agent_id) if ctx.agent_id else None
        record = ToolCall(
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            run_id=ctx.run_id,
            step_key=ctx.step_key,
            tool=tool_name,
            status="running",
            args=redact(raw_args),
        )
        session.add(record)
        await session.flush()

        def deny(reason: str) -> ToolOutcome:
            record.status = "denied"
            record.error = reason
            record.completed_at = datetime.now(UTC)
            audit(
                session,
                action="tool.denied",
                user_id=ctx.user_id,
                outcome="denied",
                target_type="tool",
                target_id=tool_name,
                detail={"reason": reason, "run_id": str(ctx.run_id), "step": ctx.step_key},
            )
            return ToolOutcome("denied", record.id, error=reason)

        def fail(reason: str) -> ToolOutcome:
            record.status = "failed"
            record.error = reason
            record.completed_at = datetime.now(UTC)
            return ToolOutcome("failed", record.id, error=reason)

        tool = self.registry.get(tool_name)
        if tool is None:
            return deny(f"Unknown tool '{tool_name}'")
        if not tool.enabled:
            return deny(tool.disabled_reason or f"Tool '{tool_name}' is turned off")
        controls = await load_controls(session, ctx.user_id)
        if controls.halted_reason:
            return deny(f"Stopped: {controls.halted_reason}")
        if agent is None or agent.owner_id != ctx.user_id:
            return deny("Tool calls must be made by one of your agents")
        if tool_name not in agent.tools:
            return deny(f"Agent '{agent.name}' is not assigned the tool '{tool_name}'")
        try:
            args = tool.input_model.model_validate(raw_args)
        except ValidationError as exc:
            return fail(f"Invalid arguments: {exc.errors(include_url=False)}")

        allowed, retry_after = self.limiter.hit(
            f"tool:{ctx.user_id}:{tool_name}", tool.rate_limit_per_minute
        )
        if not allowed:
            return fail(f"Rate limit reached for {tool_name}; try again in {retry_after}s")

        approval = None
        if needs_approval(tool.permission, agent):
            approval, state = await self._approval(ctx, tool, args, agent)
            record.approval_id = approval.id
            if state == "pending":
                record.status = "awaiting_approval"
                return ToolOutcome("awaiting_approval", record.id, approval_id=approval.id)
            # Approved: run with the arguments the user approved (possibly edited).
            edited = (approval.edited_payload or {}).get("args")
            if edited is not None:
                try:
                    args = tool.input_model.model_validate(edited)
                except ValidationError as exc:
                    return fail(f"Edited arguments are invalid: {exc.errors(include_url=False)}")
                record.args = redact(edited)
            approval.consumed_at = datetime.now(UTC)

        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(tool.run(ctx, args), timeout=tool.timeout_seconds)
        except TimeoutError:
            outcome = fail(f"{tool_name} timed out after {tool.timeout_seconds:.0f}s")
        except ToolError as exc:
            outcome = fail(str(exc))
        except Exception as exc:
            log.exception("tool.crashed", tool=tool_name)
            outcome = fail(f"Internal error in {tool_name}: {exc.__class__.__name__}")
        else:
            record.status = "succeeded"
            record.output = result.text[:MAX_STORED_OUTPUT]
            record.completed_at = datetime.now(UTC)
            flags = scan(result.text, source=f"tool:{tool_name}") if result.untrusted else []
            outcome = ToolOutcome(
                "succeeded",
                record.id,
                output=result.text,
                untrusted=result.untrusted,
                approval_id=approval.id if approval else None,
                security_flags=flags,
            )
        record.duration_ms = int((time.perf_counter() - started) * 1000)
        if tool.permission != Permission.read:
            audit(
                session,
                action="tool.executed",
                user_id=ctx.user_id,
                outcome=record.status,
                target_type="tool",
                target_id=tool_name,
                detail={
                    "run_id": str(ctx.run_id),
                    "step": ctx.step_key,
                    "approval_id": str(approval.id) if approval else None,
                },
            )
        return outcome

    async def _approval(
        self, ctx: ToolContext, tool, args, agent: Agent
    ) -> tuple[ApprovalRequest, str]:
        """Find an unused approval for this exact call site, or open a new request."""
        stmt = (
            select(ApprovalRequest)
            .where(
                ApprovalRequest.user_id == ctx.user_id,
                ApprovalRequest.kind == ApprovalKind.tool_call,
                ApprovalRequest.tool_name == tool.name,
                ApprovalRequest.run_id == ctx.run_id,
                ApprovalRequest.step_key == ctx.step_key,
                ApprovalRequest.status.in_([ApprovalStatus.pending, ApprovalStatus.approved]),
                ApprovalRequest.consumed_at.is_(None),
            )
            .order_by(ApprovalRequest.created_at.desc())
            .with_for_update()
        )
        existing = (await ctx.session.execute(stmt)).scalars().first()
        if existing is not None:
            # An approval covers the arguments it showed; different arguments need a new one.
            same = existing.payload.get("args") == args.model_dump(mode="json")
            if existing.status == ApprovalStatus.approved and same:
                return existing, "approved"
            if existing.status == ApprovalStatus.pending and same:
                return existing, "pending"
            existing.status = ApprovalStatus.cancelled
            existing.response_note = "Superseded by a call with different arguments."
        approval = ApprovalRequest(
            user_id=ctx.user_id,
            run_id=ctx.run_id,
            step_key=ctx.step_key,
            agent_id=agent.id,
            kind=ApprovalKind.tool_call,
            status=ApprovalStatus.pending,
            risk="high" if tool.permission == Permission.external else "medium",
            title=f"{agent.name} wants to use {tool.name}",
            summary=tool.approval_summary(args),
            tool_name=tool.name,
            payload={"args": args.model_dump(mode="json")},
        )
        ctx.session.add(approval)
        await ctx.session.flush()
        await notify(
            ctx.session,
            ctx.user_id,
            kind="approval_requested",
            severity="warning",
            title=approval.title,
            body=approval.summary[:500],
            link="/approvals",
            dedupe_key=f"approval:{approval.id}",
        )
        return approval, "pending"
