"""Shared allowlists for the live site, public archive and showcase."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy.orm import Query, Session

from app.config import settings
from app.middleware.actor import Actor
from app.models.participant import Participant
from app.models.participant_member import ParticipantMember
from app.models.project import Project
from app.models.score import Score
from app.models.submission import Submission
from app.models.user import User
from app.schemas.participants import ParticipantPublicResponse
from app.schemas.projects import SubmissionResponse
from app.services.submissions import participant_ids_for_actor


def public_participants(db: Session) -> Query[Participant]:
    return db.query(Participant).filter(
        Participant.event_id == settings.event_id,
        Participant.status == "active",
        Participant.is_waiting.is_(False),
    )


def visible_projects(db: Session, actor: Actor | None = None) -> Query[Project]:
    """The project list, detail, activity feed and showcase share one visibility rule."""
    query = db.query(Project).filter_by(event_id=settings.event_id)
    if not (actor and actor.is_admin):
        query = query.filter(Project.status != "rejected")
    return query


def public_finals(db: Session, event_id: str | None = None) -> Query[Submission]:
    """Eligibility is identical across live standings, voting and archives."""
    event_id = event_id or settings.event_id
    return (
        db.query(Submission)
        .join(Participant, Participant.id == Submission.participant_id)
        .join(Project, Project.id == Submission.project_id)
        .filter(
            Participant.event_id == event_id,
            Participant.status == "active",
            Participant.is_waiting.is_(False),
            Project.event_id == event_id,
            Project.status != "rejected",
            Submission.event_id == event_id,
            Submission.status == "final",
        )
    )


class PublicProfiles:
    """Load the opt-in fields for a roster in a single query."""

    def __init__(self, db: Session):
        self.profiles = {
            row.participant_id: row
            for row in (
                db.query(
                    ParticipantMember.participant_id,
                    User.publish_profile,
                    User.publish_portrait,
                    User.portrait_path,
                )
                .join(User, User.id == ParticipantMember.user_id)
                .join(Participant, Participant.id == ParticipantMember.participant_id)
                .filter(
                    Participant.type == "human",
                    Participant.event_id == settings.event_id,
                    User.status == "active",
                )
            )
        }

    def identified(self, participant: Participant) -> bool:
        if participant.type != "human":
            return True
        profile = self.profiles.get(participant.id)
        return bool(profile and profile.publish_profile)

    def name(self, participant: Participant) -> str:
        if self.identified(participant):
            return participant.display_name
        alias = hashlib.sha256(participant.id.encode()).hexdigest()[:8]
        return f"Participant {alias}"

    def portrait(self, participant: Participant) -> str | None:
        profile = self.profiles.get(participant.id)
        if profile and profile.publish_portrait:
            return profile.portrait_path
        return None

    def participant(self, participant: Participant) -> ParticipantPublicResponse:
        # A team's crest is public. A human portrait needs its own consent.
        image = participant.image
        if participant.type == "human":
            portrait = self.portrait(participant)
            image = f"/uploads/{portrait}" if portrait else None
        return ParticipantPublicResponse(
            id=participant.id,
            event_id=participant.event_id,
            type=participant.type,
            display_name=self.name(participant),
            affiliation=participant.affiliation if self.identified(participant) else None,
            status=participant.status,
            image=image,
        )


@dataclass
class SubmissionAccess:
    db: Session
    admin: bool
    owned: set[str]

    @classmethod
    def for_actor(cls, db: Session, actor: Actor | None) -> SubmissionAccess:
        admin = bool(actor and actor.is_admin)
        owned = participant_ids_for_actor(db, actor) if actor and not admin else set()
        return cls(db, admin, owned)

    def query(self) -> Query[Submission]:
        query = self.db.query(Submission).filter_by(event_id=settings.event_id)
        if self.admin:
            return query
        eligible = public_finals(self.db).with_entities(Submission.id)
        return query.filter(
            Submission.id.in_(eligible.statement) | Submission.participant_id.in_(self.owned)
        )

    def get(self, submission_id: str) -> Submission:
        sub = self.query().filter(Submission.id == submission_id).first()
        if not sub:
            raise HTTPException(404, "submission not found")
        return sub

    def response(self, submission: Submission) -> SubmissionResponse:
        item = SubmissionResponse.model_validate(submission)
        if not self.admin and submission.participant_id not in self.owned:
            item.payload_json = None
        return item


def public_scorer(version: str | None) -> str | None:
    if not version:
        return None
    if re.fullmatch(r"default-[\d.]+|wasm:sha256:[a-f0-9]{64}", version):
        return version
    return "manual"


def public_breakdown(score: Score) -> dict[str, float]:
    """Only names from the built-in rubric can be published verbatim."""
    try:
        data = json.loads(score.breakdown_json or "{}")
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        key: value
        for key, value in data.items()
        if key in {"title", "description", "files", "payload", "payload_json"}
        and isinstance(value, (int, float))
    }


PUBLIC_ACTIONS = frozenset(
    {
        "event.transition",
        "project.approved",
        "submission.finalised",
        "score.rendered",
        "team.created",
        "announcement.published",
        "awards.published",
    }
)
