"""email.send: the one Phase 4 tool that acts outside TraceForge.

It is an "external" tool, so every call waits for the user's approval of the exact message
(recipient, subject and body), and the user can edit it before approving. It is also switched
off unless the deployment sets TRACEFORGE_EMAIL_SEND_ENABLED=true and an SMTP host. The SMTP
user name and password are read server-side from the user's secret vault and never reach a
prompt, a log or the frontend.
"""

from __future__ import annotations

import asyncio
import smtplib
import ssl
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.message import EmailMessage

from pydantic import BaseModel, EmailStr, Field

from app.core.config import get_settings
from app.models import OutboxMessage, OutboxStatus
from app.security.vault import SecretNotFound, VaultUnavailable, read_secret
from app.tools.base import Permission, Tool, ToolContext, ToolError, ToolResult

Sender = Callable[[EmailMessage, str, str], Awaitable[None]]


class EmailSendInput(BaseModel):
    to_address: EmailStr
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20_000)
    outbox_message_id: uuid.UUID | None = None


async def smtp_send(message: EmailMessage, username: str, password: str) -> None:
    settings = get_settings()

    def _send() -> None:
        with smtplib.SMTP(settings.smtp_host or "", settings.smtp_port, timeout=30) as smtp:
            if settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            smtp.login(username, password)
            smtp.send_message(message)

    await asyncio.to_thread(_send)


class EmailSend(Tool):
    name = "email.send"
    description = (
        "Send an email through the user's own SMTP account. Always asks for approval of the "
        "exact message first. Switched off unless the deployment enables sending."
    )
    permission = Permission.external
    input_model = EmailSendInput
    output_description = "Confirmation that the message was handed to the mail server"
    auth = "secret:smtp_username + secret:smtp_password"
    rate_limit_per_minute = 5

    def __init__(self, *, enabled: bool | None = None, sender: Sender | None = None) -> None:
        settings = get_settings()
        if enabled is None:
            enabled = bool(
                settings.email_send_enabled and settings.smtp_host and settings.smtp_from_address
            )
        self.enabled = enabled
        self.disabled_reason = (
            None
            if enabled
            else "Email sending is switched off on this deployment. Drafts stay in the outbox; "
            "copy them into your own mail app to send."
        )
        self.sender = sender or smtp_send

    def approval_summary(self, args: EmailSendInput) -> str:
        preview = " ".join(args.body.split())[:300]
        return f"Send email to {args.to_address}, subject '{args.subject}': {preview}"

    async def run(self, ctx: ToolContext, args: EmailSendInput) -> ToolResult:
        settings = get_settings()
        outbox = None
        if args.outbox_message_id:
            outbox = await ctx.session.get(OutboxMessage, args.outbox_message_id)
            if outbox is None or outbox.owner_id != ctx.user_id:
                raise ToolError("That outbox message doesn't exist")
            if outbox.status == OutboxStatus.sent:
                raise ToolError("That message was already sent")
        try:
            username = await read_secret(ctx.session, ctx.user_id, "smtp_username")
            password = await read_secret(ctx.session, ctx.user_id, "smtp_password")
        except SecretNotFound as exc:
            raise ToolError(
                "Add secrets named smtp_username and smtp_password in Settings first"
            ) from exc
        except VaultUnavailable as exc:
            raise ToolError("The secret vault isn't configured on this deployment") from exc

        message = EmailMessage()
        message["From"] = settings.smtp_from_address or username
        message["To"] = str(args.to_address)
        message["Subject"] = args.subject
        message.set_content(args.body)
        try:
            await self.sender(message, username, password)
        except (smtplib.SMTPException, OSError) as exc:
            if outbox is not None:
                outbox.status = OutboxStatus.failed
                outbox.error = exc.__class__.__name__
            raise ToolError(
                f"The mail server refused the message ({exc.__class__.__name__})"
            ) from exc
        if outbox is not None:
            outbox.status = OutboxStatus.sent
            outbox.sent_at = datetime.now(UTC)
            outbox.to_address = str(args.to_address)
            outbox.subject, outbox.body = args.subject, args.body
        return ToolResult(
            text=f"Sent '{args.subject}' to {args.to_address}.",
            data={"to": str(args.to_address)},
            untrusted=False,
        )
