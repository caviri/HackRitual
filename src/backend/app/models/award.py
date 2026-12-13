"""Optional, one-person-one-vote awards, separate from automatic scoring."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Award(Base):
    __tablename__ = "awards"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    event_id: Mapped[str] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String)
    criteria: Mapped[str] = mapped_column(String)
    electorate: Mapped[str] = mapped_column(String)
    state: Mapped[str] = mapped_column(String, default="draft")
    judge_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Snapshot IDs only. Eligibility and publication permissions stay live.
    nominee_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    tally: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)

    __table_args__ = (UniqueConstraint("event_id", "title", name="uq_awards_event_title"),)


class AwardVote(Base):
    __tablename__ = "award_votes"

    award_id: Mapped[str] = mapped_column(
        ForeignKey("awards.id", ondelete="CASCADE"), primary_key=True
    )
    voter_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
