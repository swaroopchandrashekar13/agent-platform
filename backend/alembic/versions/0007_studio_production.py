"""Add per-owner production settings, jobs and bounded, expiring approvals."""

import sqlalchemy as sa

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("studio_links", sa.Column("production", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("studio_links", "production")
