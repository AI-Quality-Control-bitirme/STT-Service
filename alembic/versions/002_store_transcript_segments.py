"""Store diarized transcript segments alongside the original text."""

import sqlalchemy as sa
from alembic import op

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("transcriptions", sa.Column("segments", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("transcriptions", "segments")
