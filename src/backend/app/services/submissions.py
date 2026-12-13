"""
Submission rules — the gates the work must pass through.

The lifecycle (Step 06) decides *when* work may be offered; the event config
decides *how much*. This module holds both checks plus the ownership map, so the
router stays thin and the rules are tested in one place.

Offerings are accepted only while the event is OPEN, capped per participant over
a rolling window, and may be withdrawn only by their owners while still OPEN.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.middleware.actor import Actor
from app.models.event import Event
from app.models.participant import Participant
from app.models.project import Project
from app.models.score import Score
from app.models.submission import Submission
from app.schemas.projects import SubmissionCreate
from app.services import metrics_service
from app.services.audit import log_action
from app.services.event import event_actions, event_for_write, get_event, load_config
from app.services.participants import get_user_participants
from app.services.receipts import RequestReceipt
from app.services.scoring_service import score_submission


# --------------------------------------------------------------------------- #
# State gating (ties Step 07 to the Step 06 ritual)
# --------------------------------------------------------------------------- #
def require_open(db: Session) -> Event:
    """Raise 409 unless the event is OPEN — the only state that accepts work."""
    event = event_for_write(db)
    if not event_actions(db, event)["submit"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "Submissions are closed.")
    return event


def require_eligible(
    db: Session, actor: Actor, work: Submission | SubmissionCreate, event: Event
) -> tuple[Participant, Project]:
    """Recheck all mutable eligibility rules after taking the writer slot.

    A draft can outlive a membership, a proposal decision or a policy change.
    The owner can still read the saved work even if writes are now closed.
    """
    identity = actor.user or actor.agent
    current = db.get(type(identity), identity.id, populate_existing=True) if identity else None
    if current is None or current.status != "active":
        raise HTTPException(403, "An active account is required.")
    participant = db.get(Participant, work.participant_id, populate_existing=True)
    if not participant or participant.event_id != event.id:
        raise HTTPException(400, "unknown participant")
    if not actor.is_admin and participant.id not in participant_ids_for_actor(db, actor):
        raise HTTPException(403, "Choose one of your own participants.")
    if participant.status != "active" or participant.is_waiting:
        raise HTTPException(403, "Only confirmed, active participants can submit.")
    if actor.agent and load_config(event)["agent_policy"] != "allowed":
        raise HTTPException(403, "Agent submissions are disabled.")
    project = db.get(Project, work.project_id, populate_existing=True)
    if not project or project.event_id != event.id:
        raise HTTPException(400, "unknown project")
    if project.status == "rejected":
        raise HTTPException(409, "This project was rejected.")
    return participant, project


def require_editable(db: Session, actor: Actor, submission: Submission) -> None:
    """Only an open draft may gain, lose, or replace evidence."""
    event = require_open(db)
    db.refresh(submission)
    require_eligible(db, actor, submission, event)
    if submission.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a draft can be edited.")


def offer(
    db: Session, actor: Actor, payload: SubmissionCreate, receipt: RequestReceipt
) -> Submission:
    """Record one draft. Version, cap, score and receipt share the writer slot."""
    previous = receipt.replay(db, Submission)
    if previous:
        assert_can_act_on(db, actor, previous)
        return previous

    event = require_open(db)
    participant, project = require_eligible(db, actor, payload, event)
    enforce_submission_limit(db, participant.id)
    latest = (
        db.query(func.max(Submission.version))
        .filter_by(project_id=project.id, participant_id=participant.id)
        .scalar()
    )
    user_id = actor.user.id if actor.user else None
    draft = Submission(
        **payload.model_dump(),
        event_id=event.id,
        version=(latest or 0) + 1,
        status="draft",
        created_by_user_id=user_id,
        modified_by_user_id=user_id,
    )
    db.add(draft)
    db.flush()
    receipt.record(db, draft.id)
    log_action(
        db,
        "submission.offered",
        actor_id=user_id,
        target_type="submission",
        target_id=draft.id,
        metadata={"project": project.title, "version": draft.version},
    )
    if load_config(event)["auto_score"]:
        score_submission(db, draft.id)
    metrics_service.increment(db, "agent_submissions_count" if actor.agent else "submissions_count")
    db.commit()
    db.refresh(draft)
    return draft


def discard_previews(db: Session, submission: Submission) -> None:
    """A verdict on a draft cannot describe the version that leaves the editor."""
    if submission.status == "draft":
        db.query(Score).filter(Score.submission_id == submission.id).delete()


def withdraw(db: Session, submission: Submission, user_id: str | None) -> None:
    if submission.status == "withdrawn":
        return
    discard_previews(db, submission)
    submission.status = "withdrawn"
    submission.modified_by_user_id = user_id
    log_action(
        db,
        "submission.withdrawn",
        actor_id=user_id,
        target_type="submission",
        target_id=submission.id,
        metadata={"title": submission.title, "version": submission.version},
    )


def finalize(db: Session, submission: Submission, user_id: str | None) -> None:
    """Seal current text and already-uploaded evidence in the same transaction."""
    discard_previews(db, submission)
    submission.status = "final"
    db.flush()
    if load_config(get_event(db))["auto_score"]:
        score_submission(db, submission.id)
    log_action(
        db,
        "submission.finalised",
        actor_id=user_id,
        target_type="submission",
        target_id=submission.id,
        metadata={"title": submission.title, "version": submission.version},
    )


# --------------------------------------------------------------------------- #
# Submission limits (from event config)
# --------------------------------------------------------------------------- #
def submission_count_in_window(
    db: Session, participant_id: str, window_hours: int
) -> int:
    """Count a participant's live submissions within the rolling window."""
    window_start = datetime.utcnow() - timedelta(hours=window_hours)
    return (
        db.query(Submission)
        .filter(
            Submission.participant_id == participant_id,
            Submission.created_at >= window_start,
            Submission.status != "withdrawn",
        )
        .count()
    )


def enforce_submission_limit(db: Session, participant_id: str) -> None:
    """
    Raise 429 if the participant has reached the configured cap for the window.

    Withdrawn submissions don't count, so withdrawing frees a slot.
    """
    config = load_config(get_event(db))
    limit = config["submission_limit_per_participant"]
    window = config["submission_limit_window_hours"]
    count = submission_count_in_window(db, participant_id, window)
    if count >= limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"submission limit reached: {limit} per {window}h window",
        )


# --------------------------------------------------------------------------- #
# Ownership
# --------------------------------------------------------------------------- #
def participant_ids_for_actor(db: Session, actor: Actor) -> set[str]:
    """The participant ids the actor may act on behalf of.

    Humans own the participants they are a member of; an agent owns every
    participant its credential is linked to — its own `agent` participant
    plus any team it has been enlisted into (Step 13).
    """
    if actor.user is not None:
        return {p.id for p in get_user_participants(db, actor.user.id)}
    if actor.agent is not None:
        from app.models.participant_member import ParticipantMember

        rows = (
            db.query(ParticipantMember.participant_id)
            .filter(ParticipantMember.agent_id == actor.agent.id)
            .all()
        )
        return {r[0] for r in rows}
    return set()


def assert_can_act_on(db: Session, actor: Actor, submission: Submission) -> None:
    """Raise 403 unless the actor owns the submission's participant, or is admin."""
    if actor.is_admin:
        return
    if submission.participant_id in participant_ids_for_actor(db, actor):
        return
    raise HTTPException(
        status.HTTP_403_FORBIDDEN, "not your submission"
    )
