"""Admission is allocated once per human, independent of team memberships.

Callers reserve the event writer slot before changing seats. Zero means no
limit, so existing installations need no setup. All promotions are FIFO.
"""

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.event import Event
from app.models.participant import Participant
from app.models.participant_member import ParticipantMember
from app.models.user import User
from app.services.audit import log_action
from app.services.event import get_event, load_config


def _people(db: Session, event: Event):
    return db.query(Participant).filter_by(event_id=event.id, status="active", type="human")


def _confirmed_count(db: Session, event: Event) -> int:
    return _people(db, event).filter_by(is_waiting=False).count()


def fill_seats(db: Session, event: Event, *, actor_id: str | None = None) -> None:
    db.flush()
    limit = load_config(event)["event_capacity"]
    waiting = (
        _people(db, event)
        .filter_by(is_waiting=True)
        .order_by(func.coalesce(Participant.waiting_since, Participant.created_at), Participant.id)
    )
    if limit:
        waiting = waiting.limit(max(0, limit - _confirmed_count(db, event)))
    for person in waiting:
        person.is_waiting = False
        person.waiting_since = None
        log_action(
            db,
            "participant.promoted",
            actor_id=actor_id,
            target_type="participant",
            target_id=person.id,
        )
    db.flush()


def admit(db: Session, person: Participant) -> None:
    """Allocate before inserting a new participant or restoring a disabled one."""
    if person.type != "human":
        return
    event = get_event(db)
    limit = load_config(event)["event_capacity"]
    if limit:
        fill_seats(db, event)
    person.is_waiting = bool(limit and _confirmed_count(db, event) >= limit)
    person.waiting_since = datetime.utcnow() if person.is_waiting else None


def validate_capacities(db: Session, event: Event, changes: dict) -> None:
    limit = changes.get("event_capacity")
    if limit and _confirmed_count(db, event) > limit:
        raise HTTPException(409, "Capacity cannot be lower than the number of confirmed people.")
    team_limit = changes.get("team_capacity")
    if team_limit:
        full = (
            db.query(Participant.id)
            .join(ParticipantMember)
            .filter(
                Participant.event_id == event.id,
                Participant.type == "team",
                Participant.status == "active",
            )
            .group_by(Participant.id)
            .having(func.count(ParticipantMember.id) > team_limit)
            .first()
        )
        if full:
            raise HTTPException(409, "Capacity cannot be lower than an existing team size.")


def require_team_room(db: Session, team: Participant) -> None:
    event = get_event(db)
    if team.status != "active" or team.is_waiting or team.event_id != event.id:
        raise HTTPException(409, "Only an active team can receive members.")
    limit = load_config(event)["team_capacity"]
    if limit and db.query(ParticipantMember).filter_by(participant_id=team.id).count() >= limit:
        raise HTTPException(409, "This team is full.")


def require_confirmed(db: Session, user: User) -> None:
    event = get_event(db)
    person = (
        db.query(Participant)
        .join(ParticipantMember)
        .filter(
            Participant.event_id == event.id,
            Participant.type == "human",
            ParticipantMember.user_id == user.id,
        )
        .first()
    )
    if person and (person.status != "active" or person.is_waiting):
        raise HTTPException(409, "A confirmed place is required to join a team.")
    if not person and load_config(event)["event_capacity"]:
        raise HTTPException(409, "Register for a place before joining a team.")


def _remove_team_seats(db: Session, person: Participant) -> None:
    owners = db.query(ParticipantMember.user_id).filter_by(participant_id=person.id)
    seats = (
        db.query(ParticipantMember, Participant)
        .join(Participant)
        .filter(
            ParticipantMember.user_id.in_(owners.statement),
            Participant.type == "team",
            Participant.event_id == person.event_id,
            Participant.status == "active",
        )
        .all()
    )
    for seat, team in seats:
        if seat.role_in_team == "captain":
            humans = (
                db.query(ParticipantMember)
                .filter(
                    ParticipantMember.participant_id == team.id,
                    ParticipantMember.user_id.isnot(None),
                )
                .count()
            )
            if humans > 1:
                raise HTTPException(
                    409, f"Transfer captaincy of {team.display_name} before dropping this person."
                )
            team.status = "disabled"
        else:
            db.delete(seat)


def change_status(
    db: Session, person: Participant, status: str, admin_id: str, reason: str
) -> None:
    previous = person.status
    if status == previous:
        return
    if person.type == "human":
        if status == "active":
            admit(db, person)
        elif previous == "active":
            _remove_team_seats(db, person)
            person.is_waiting = False
            person.waiting_since = None
    person.status = status
    log_action(
        db,
        "participant.status_changed",
        actor_id=admin_id,
        target_type="participant",
        target_id=person.id,
        metadata={"from": previous, "to": status, "reason": reason},
    )
    if person.type == "human" and previous == "active":
        fill_seats(db, get_event(db), actor_id=admin_id)
