"""Private event roster and atomic, audited day-of adjustments."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.middleware.auth import require_admin
from app.models.agent import Agent
from app.models.application import Application
from app.models.participant import Participant
from app.models.participant_member import ParticipantMember
from app.models.submission import Submission
from app.models.user import User
from app.schemas.roster import (
    AttendanceChange,
    MemberMove,
    Roster,
    RosterCounts,
    RosterEntry,
    RosterMember,
)
from app.services.audit import log_action
from app.services.capacity import change_status, require_confirmed, require_team_room
from app.services.event import event_actions, event_for_write, is_gathering

router = APIRouter(prefix="/api/admin/roster", tags=["participants"])


@router.get("", response_model=Roster)
def roster(
    response: Response,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Roster:
    """Return the entire roster in three queries, with no passwords or invite codes."""
    response.headers["Cache-Control"] = "private, no-store"
    totals = RosterCounts()
    rows = {}
    people = (
        db.query(Participant)
        .filter_by(event_id=settings.event_id)
        .order_by(
            Participant.is_waiting,
            Participant.waiting_since,
            Participant.created_at,
            Participant.id,
        )
    )
    for p in people:
        rows[p.id] = RosterEntry(
            id=p.id,
            type=p.type,
            display_name=p.display_name,
            status=p.status,
            is_waiting=p.is_waiting,
        )
        if p.status != "active":
            continue
        if p.type == "human":
            if p.is_waiting:
                totals.waiting += 1
            else:
                totals.confirmed += 1
        elif p.type == "team":
            totals.teams += 1
        elif p.type == "agent":
            totals.agents += 1

    members = (
        db.query(ParticipantMember, User, Agent, Application)
        .select_from(ParticipantMember)
        .join(Participant, Participant.id == ParticipantMember.participant_id)
        .outerjoin(User, User.id == ParticipantMember.user_id)
        .outerjoin(Agent, Agent.id == ParticipantMember.agent_id)
        .outerjoin(Application, Application.user_id == User.id)
        .filter(Participant.event_id == settings.event_id)
        .order_by(ParticipantMember.role_in_team, ParticipantMember.id)
    )
    for member, user, agent, application in members:
        rows[member.participant_id].members.append(
            RosterMember(
                member_id=member.id,
                user_id=member.user_id,
                agent_id=member.agent_id,
                display_name=user.display_name if user else agent.name if agent else None,
                email=user.email if user else None,
                role_in_team=member.role_in_team,
                application_id=application.id if application else None,
                application_status=application.status if application else None,
            )
        )

    counts = (
        db.query(Submission.participant_id, Submission.status, func.count(Submission.id))
        .filter(Submission.event_id == settings.event_id, Submission.status.in_(("draft", "final")))
        .group_by(Submission.participant_id, Submission.status)
    )
    for pid, status, count in counts:
        if pid in rows:
            if status == "final":
                rows[pid].final_count = count
            else:
                rows[pid].draft_count = count
    return Roster(entries=list(rows.values()), totals=totals)


@router.patch("/{participant_id}")
def attendance(
    participant_id: str,
    body: AttendanceChange,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> dict:
    event = event_for_write(db)
    if not is_gathering(event):
        raise HTTPException(409, "Attendance is locked.")
    person = db.get(Participant, participant_id)
    if not person or person.type != "human" or person.event_id != event.id:
        raise HTTPException(404, "Person not found.")
    if person.status == "banned":
        raise HTTPException(409, "Resolve the ban before changing attendance.")
    target = "disabled" if body.action == "drop" else "active"
    change_status(db, person, target, admin.id, body.reason)
    db.commit()
    return {"status": person.status, "is_waiting": person.is_waiting}


@router.post("/move")
def move_member(
    body: MemberMove,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> dict:
    event = event_for_write(db)
    if not event_actions(db, event)["teams"]:
        raise HTTPException(409, "Team changes are closed.")
    member = db.get(ParticipantMember, body.member_id)
    source = db.get(Participant, member.participant_id) if member else None
    target = db.get(Participant, body.team_id)
    if (
        not source
        or not target
        or any(team.event_id != event.id or team.type != "team" for team in (source, target))
    ):
        raise HTTPException(404, "Team or membership not found.")
    if not member.user_id or member.role_in_team != "member":
        raise HTTPException(409, "Move a human member after handing over captaincy.")
    user = db.get(User, member.user_id)
    if not user or user.status != "active":
        raise HTTPException(409, "Only active users can move.")
    require_confirmed(db, user)
    require_team_room(db, target)
    if db.query(ParticipantMember).filter_by(participant_id=target.id, user_id=user.id).first():
        raise HTTPException(409, "Already on the destination team.")
    member.participant_id = target.id
    log_action(
        db,
        "team.member_moved",
        actor_id=admin.id,
        target_type="membership",
        target_id=member.id,
        metadata={"from": source.id, "to": target.id, "reason": body.reason},
    )
    db.commit()
    return {"team_id": target.id, "member_id": member.id}
