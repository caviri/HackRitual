"""Keep queue order separate from the original registration timestamp."""

import sqlalchemy as sa

from alembic import op

revision = "ea7d144bd32c"
down_revision = "c43b01f6c32e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("participants", sa.Column("waiting_since", sa.DateTime(), nullable=True))
    op.execute("UPDATE participants SET waiting_since=created_at WHERE is_waiting=1")


def downgrade() -> None:
    with op.batch_alter_table("participants") as batch:
        batch.drop_column("waiting_since")
