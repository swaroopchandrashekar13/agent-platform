from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, Numeric
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._common import Timestamps


class BudgetPolicy(Timestamps, Base):
    """Per-user spending policy. One row per user; also used as the lock for reservations."""

    __tablename__ = "budget_policies"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    monthly_limit_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("5.00"), nullable=False
    )
    daily_limit_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("0.50"), nullable=False
    )
    paid_calls_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    max_tokens_per_request: Mapped[int] = mapped_column(Integer, default=2048, nullable=False)
    # {"anthropic": "2.00"} - monthly USD caps per provider / per model id.
    provider_monthly_limits: Mapped[dict[str, str]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    model_monthly_limits: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
