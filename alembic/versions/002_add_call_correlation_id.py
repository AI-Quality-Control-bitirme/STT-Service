"""add nullable correlation_id to calls

Revision ID: 003
Revises: 002
Create Date: 2026-12-13

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "calls",
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index(
        op.f("ix_calls_correlation_id"), "calls", ["correlation_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_calls_correlation_id"), table_name="calls")
    op.drop_column("calls", "correlation_id")
