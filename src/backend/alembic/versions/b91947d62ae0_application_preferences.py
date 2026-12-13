"""Keep the questions and publication choices in force when a petition was filed."""

import sqlalchemy as sa

from alembic import op

revision = "b91947d62ae0"
down_revision = "a8c3d9ef6240"
branch_labels = None
depends_on = None

_PREFERENCES = ("publish_profile", "publish_portrait")
_LISTS = ("question_snapshot", "skills", "ranked_project_interests")


def upgrade() -> None:
    op.create_table(
        "application_forms",
        sa.Column(
            "event_id",
            sa.String(),
            sa.ForeignKey("events.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("questions", sa.JSON(), nullable=False),
    )
    for table in ("users", "applications"):
        for field in _PREFERENCES:
            op.add_column(
                table, sa.Column(field, sa.Boolean(), nullable=False, server_default=sa.false())
            )
    for field in _LISTS:
        op.add_column(
            "applications", sa.Column(field, sa.JSON(), nullable=False, server_default="[]")
        )
    op.add_column(
        "applications", sa.Column("answers", sa.JSON(), nullable=False, server_default="{}")
    )


def downgrade() -> None:
    for table in ("users", "applications"):
        for field in _PREFERENCES:
            op.drop_column(table, field)
    for field in (*_LISTS, "answers"):
        op.drop_column("applications", field)
    op.drop_table("application_forms")
