from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ApplicationForm(Base):
    """The current event's extra questions. An absent form means no extras."""

    __tablename__ = "application_forms"

    event_id: Mapped[str] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    questions: Mapped[list[dict]] = mapped_column(JSON, default=list)


class Application(Base):
    """A request to join the event, filed through the public form or a CSV
    import. Approval creates a User with a generated access password; the
    admin panel is then the distribution desk for that credential."""

    __tablename__ = "applications"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str] = mapped_column(String, nullable=False)
    team: Mapped[str | None] = mapped_column(String, nullable=True)
    project_interest: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Preserve the form as filed, including the original permissions. Later
    # profile changes affect the user, never this record.
    question_snapshot: Mapped[list[dict]] = mapped_column(JSON, default=list, server_default="[]")
    answers: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    skills: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    ranked_project_interests: Mapped[list[str]] = mapped_column(
        JSON, default=list, server_default="[]"
    )
    publish_profile: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    publish_portrait: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="pending"
    )  # pending|approved|rejected
    source: Mapped[str] = mapped_column(String, nullable=False, default="form")  # form|import
    user_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_by: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_applications_email", "email", unique=True),
        Index("ix_applications_status", "status"),
    )
