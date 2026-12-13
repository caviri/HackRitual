"""Preserve unassigned submissions and require a project on all future writes."""

from uuid import uuid4

import sqlalchemy as sa

from alembic import op

revision = "a8c3d9ef6240"
down_revision = "f7ac23d4e581"
branch_labels = None
depends_on = None


def upgrade() -> None:
    db = op.get_bind()
    # Multiple NULL projects can share a participant and version. Give each a
    # separate, non-public placeholder rather than renumbering or losing work.
    unassigned = (
        db.execute(
            sa.text("SELECT id, event_id, participant_id FROM submissions WHERE project_id IS NULL")
        )
        .mappings()
        .all()
    )
    for row in unassigned:
        params = {**row, "project": str(uuid4())}
        db.execute(
            sa.text("""
            INSERT INTO projects (id, event_id, proposed_by_participant_id, title,
                                  description, status, created_at, modified_at)
            VALUES (:project, :event_id, :participant_id, 'Recovered submission',
                    'Previously unassigned work. Review before publishing.',
                    'rejected', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """),
            params,
        )
        db.execute(sa.text("UPDATE submissions SET project_id=:project WHERE id=:id"), params)
    with op.batch_alter_table("submissions") as batch:
        batch.alter_column("project_id", existing_type=sa.String(), nullable=False)


def downgrade() -> None:
    # Retain recovered projects, which may have since been edited by a keeper.
    with op.batch_alter_table("submissions") as batch:
        batch.alter_column("project_id", existing_type=sa.String(), nullable=True)
