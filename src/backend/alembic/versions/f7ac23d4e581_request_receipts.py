"""Record successful creates so clients can safely retry a lost response."""

import sqlalchemy as sa

from alembic import op

revision = "f7ac23d4e581"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "receipts",
        sa.Column("key_hash", sa.String(64), primary_key=True),
        sa.Column("body_hash", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("receipts")
