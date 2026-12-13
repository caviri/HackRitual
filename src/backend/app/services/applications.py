"""
Applications service — the petition desk.

Public visitors file an application; the keeper approves or rejects. Approval
mints a User with a generated access password, which the admin then delivers
by hand (copy/mailto in the panel). CSV imports reuse the same machinery with
`source="import"` and immediate approval.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.config import settings
from app.models.application import Application, ApplicationForm
from app.models.user import User
from app.schemas.applications import (
    Answer,
    ApplicationCreate,
    ApplicationQuestion,
    ApplicationQuestionsUpdate,
)
from app.services.audit import log_action
from app.services.passwords import access_key_verifier, generate_unique_password

logger = logging.getLogger(__name__)


class ApplicationError(Exception):
    """Raised on conflicts (duplicate email, already decided)."""


class InvalidAnswer(ValueError):
    """An answer failed validation against the current event's questions."""


def current_questions(db: Session) -> list[ApplicationQuestion]:
    form = db.get(ApplicationForm, settings.event_id)
    return [ApplicationQuestion.model_validate(q) for q in form.questions] if form else []


def replace_questions(db: Session, body: ApplicationQuestionsUpdate, actor_id: str) -> None:
    """Replace the live form. Saved petitions carry their own snapshots."""
    if body.previous_questions is not None and body.previous_questions != current_questions(db):
        raise ApplicationError("Another keeper edited these questions. Reload them before saving.")
    form = db.get(ApplicationForm, settings.event_id)
    if form is None:
        form = ApplicationForm(event_id=settings.event_id)
        db.add(form)
    form.questions = [q.model_dump() for q in body.questions]
    log_action(
        db,
        "application.questions_updated",
        actor_id=actor_id,
        target_type="event",
        target_id=settings.event_id,
        metadata={"count": len(form.questions)},
    )


def _accepts(question: ApplicationQuestion, answer: Answer) -> bool:
    if question.type == "boolean":
        return isinstance(answer, bool)
    if question.type == "number":
        return type(answer) in (int, float)  # A yes/no answer is distinct from 0 and 1.
    if question.type == "single_choice":
        return answer in question.options
    if question.type == "multiple_choice":
        return (
            isinstance(answer, list)
            and bool(answer)
            and len(set(answer)) == len(answer)
            and set(answer).issubset(question.options)
        )
    limit = 200 if question.type == "short_text" else 2000
    return isinstance(answer, str) and bool(answer.strip()) and len(answer) <= limit


def create_application(db: Session, body: ApplicationCreate) -> Application:
    """Validate and freeze the answers against the same form under the write lock."""
    questions = current_questions(db)
    if body.presented_questions is not None and body.presented_questions != questions:
        raise ApplicationError(
            "The questions changed. Refresh the questions and review your answers."
        )
    if body.answers.keys() - {question.id for question in questions}:
        raise InvalidAnswer("An answer does not match any current question.")
    for question in questions:
        if question.id not in body.answers:
            if question.required:
                raise InvalidAnswer(f"Please answer “{question.label}”")
        elif not _accepts(question, body.answers[question.id]):
            raise InvalidAnswer(f"Check your answer to “{question.label}”")

    email = body.email
    if db.query(Application).filter(Application.email == email).first():
        raise ApplicationError("An application with this email already exists.")
    if db.query(User).filter(User.email == email).first():
        raise ApplicationError("A user with this email already exists.")

    application = Application(
        name=body.name,
        email=email,
        team=body.team or None,
        project_interest=(body.project_interest or "").strip() or None,
        skills=body.skills,
        ranked_project_interests=body.ranked_project_interests,
        publish_profile=body.publish_profile,
        publish_portrait=body.publish_portrait,
        question_snapshot=[question.model_dump() for question in questions],
        answers=body.answers,
        status="pending",
        source="form",
    )
    db.add(application)
    db.flush()
    return application


def approve_application(
    db: Session,
    application: Application,
    *,
    decided_by: str | None = None,
) -> tuple[User, str]:
    """Approve a petition and return the user and the one-time delivery key.

    Flushes but does not commit — caller owns the transaction.
    Raises ApplicationError if already decided or the email collided since.
    """
    if application.status != "pending":
        raise ApplicationError(f"Application is already {application.status}.")
    if db.query(User).filter(User.email == application.email).first():
        raise ApplicationError("A user with this email already exists.")

    password = generate_unique_password(db)
    user = User(
        email=application.email,
        display_name=application.name,
        role="user",
        access_key_verifier=access_key_verifier(password),
        publish_profile=application.publish_profile,
        publish_portrait=application.publish_portrait,
    )
    db.add(user)
    db.flush()

    from app.schemas.participants import ParticipantCreate
    from app.services.event import event_actions, get_event
    from app.services.participants import create_solo_participant

    # Reserve the approved person's place now, independent of their first login.
    create_solo_participant(
        db, user, ParticipantCreate(display_name=application.name[:100]), get_event(db).id
    )
    application.status = "approved"
    application.user_id = user.id
    application.decided_by = decided_by
    application.decided_at = datetime.now(UTC)

    log_action(
        db,
        "application.approved",
        actor_id=decided_by,
        target_type="application",
        target_id=application.id,
        metadata={
            "user_id": user.id,
            "registration_override": not event_actions(db, get_event(db))["register"],
        },
    )
    return user, password


def reject_application(
    db: Session,
    application: Application,
    *,
    decided_by: str | None = None,
) -> Application:
    """Reject a pending application. Flushes but does not commit."""
    if application.status != "pending":
        raise ApplicationError(f"Application is already {application.status}.")

    application.status = "rejected"
    application.decided_by = decided_by
    application.decided_at = datetime.now(UTC)

    log_action(
        db,
        "application.rejected",
        actor_id=decided_by,
        target_type="application",
        target_id=application.id,
    )
    return application
