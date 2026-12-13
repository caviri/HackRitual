"""Opt-in awards and one vote per account per category."""

import sqlalchemy as sa

from alembic import op

revision = "c43b01f6c32e"
down_revision = "d6a258fb0392"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "awards",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "event_id", sa.String(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("criteria", sa.String(), nullable=False),
        sa.Column("electorate", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("judge_ids", sa.JSON(), nullable=False),
        sa.Column("nominee_ids", sa.JSON(), nullable=False),
        sa.Column("tally", sa.JSON(), nullable=False),
        sa.UniqueConstraint("event_id", "title", name="uq_awards_event_title"),
    )
    op.create_table(
        "award_votes",
        sa.Column(
            "award_id",
            sa.String(),
            sa.ForeignKey("awards.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "voter_id", sa.String(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "submission_id",
            sa.String(),
            sa.ForeignKey("submissions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("award_votes")
    op.drop_table("awards")
