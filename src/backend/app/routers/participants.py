from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import get_current_user, require_admin
from app.models.agent import Agent
from app.models.participant import Participant
from app.models.participant_member import ParticipantMember
from app.models.user import User
from app.schemas.participants import (
    ParticipantCreate,
    ParticipantDetailResponse,
    ParticipantListResponse,
    ParticipantMemberInfo,
    ParticipantResponse,
    ParticipantStatusUpdate,
    ParticipantUpdate,
    RelatedProject,
    RelatedTeam,
    TeamAgentAdd,
    TeamCaptainTransfer,
    TeamCreate,
    TeamMemberPublic,
    TeamPublicResponse,
    TeamResponse,
)
from app.services.audit import log_action
from app.services.capacity import admit, change_status
from app.services.event import event_actions, event_for_write, is_gathering, require_registration
from app.services.participants import (
    add_agent_to_team,
    create_solo_participant,
    create_team,
    get_participant_by_id,
    get_team_by_invite_code,
    get_team_members,
    get_user_participants,
    is_team_captain,
    is_team_member,
    join_team,
    list_participants,
    regenerate_invite_code,
    remove_team_member,
    update_participant,
)
from app.services.publication import PublicProfiles, public_participants
from app.services.receipts import IdempotencyKey, RequestReceipt

router = APIRouter(prefix="/api", tags=["participants"])


def get_event_id(db: Session) -> str:
    """Get the current event ID."""
    from app.config import settings
    
    return settings.event_id


def _require_membership_open(db: Session) -> None:
    """Rosters move only while the gates are open — membership is sealed
    alongside the submissions. Admin moderation paths skip this."""
    event = event_for_write(db)
    if not event_actions(db, event)["teams"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Team membership is closed.")


def _require_mutable_roster(db: Session, user: User) -> None:
    """Keep moderation possible during review, then lock the published roster."""
    if user.role == "admin":
        if event_for_write(db).state in {"FINAL", "ARCHIVED"}:
            raise HTTPException(409, "The roster is locked.")
    else:
        _require_membership_open(db)


def _member_public(db: Session, m: ParticipantMember) -> TeamMemberPublic | None:
    """A membership row's public face — a user's display name or an agent's
    name, plus which kind holds the seat. Rows whose account is gone → None."""
    if m.user_id:
        user = db.get(User, m.user_id)
        if user is None:
            return None
        return TeamMemberPublic(
            display_name=user.display_name
            if user.publish_profile and user.display_name and user.status == "active"
            else "anonymous",
            role_in_team=m.role_in_team,
            kind="human",
        )
    if m.agent_id:
        agent = db.get(Agent, m.agent_id)
        if agent is None:
            return None
        return TeamMemberPublic(
            display_name=agent.name,
            role_in_team=m.role_in_team,
            kind="agent",
        )
    return None


def _member_info(db: Session, m: ParticipantMember) -> ParticipantMemberInfo | None:
    """A membership row's authenticated view — email for humans, never for
    agents (they have none)."""
    if m.user_id:
        user = db.get(User, m.user_id)
        return ParticipantMemberInfo(
            user_id=m.user_id,
            display_name=user.email.split("@")[0] if user else "Unknown",
            email=user.email if user else None,
            role_in_team=m.role_in_team,
        )
    if m.agent_id:
        agent = db.get(Agent, m.agent_id)
        return ParticipantMemberInfo(
            agent_id=m.agent_id,
            display_name=agent.name if agent else "Unknown agent",
            role_in_team=m.role_in_team,
        )
    return None


@router.post("/participants", response_model=ParticipantResponse, status_code=status.HTTP_201_CREATED)
def create_participant(
    data: ParticipantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a solo participant profile."""
    require_registration(db)
    if data.type != "human":
        raise HTTPException(422, "Use the dedicated team or agent registration form.")

    event_id = get_event_id(db)
    
    try:
        participant = create_solo_participant(db, current_user, data, event_id)
        log_action(db, "participant.registered", actor_id=current_user.id,
                   target_type="participant", target_id=participant.id,
                   metadata={"handle": participant.display_name})
        db.commit()
        db.refresh(participant)
        return participant
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/participants", response_model=ParticipantListResponse)
def list_participants_endpoint(
    type: str | None = Query(None, description="Filter by type (human|agent|team)"),
    status: str = Query("active", description="Filter by status"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """List all active participants (public endpoint)."""
    event_id = get_event_id(db)
    if status != "active":
        return ParticipantListResponse(
            participants=[], total=0, page=page, per_page=per_page, pages=0
        )
    profiles = PublicProfiles(db)
    participants, total = list_participants(
        db, event_id, participant_type=type, status=status, page=page, per_page=per_page
    )
    
    pages = (total + per_page - 1) // per_page
    
    return ParticipantListResponse(
        participants=[profiles.participant(p) for p in participants],
        total=total,
        page=page,
        per_page=per_page,
        pages=pages,
    )


@router.get("/participants/me", response_model=ParticipantResponse | None)
def get_own_participant(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the current user's participant profile."""
    participants = get_user_participants(db, current_user.id)
    if not participants:
        return None
    # Return the first active participant, or the first one
    for p in participants:
        if p.status == "active":
            return p
    return participants[0]


@router.patch("/participants/me", response_model=ParticipantResponse)
def update_own_participant(
    data: ParticipantUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update the current user's participant profile."""
    participants = get_user_participants(db, current_user.id)
    if not participants:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No participant profile found. Create one first.",
        )
    
    # Get the first active participant
    participant = None
    for p in participants:
        if p.status == "active":
            participant = p
            break
    
    if not participant:
        participant = participants[0]
    
    updated = update_participant(db, participant, data)
    db.commit()
    db.refresh(updated)
    return updated


@router.get("/participants/{participant_id}", response_model=ParticipantDetailResponse)
def get_participant(
    participant_id: str,
    db: Session = Depends(get_db),
):
    """Public detail for any participant, with what it is bound to: proposed
    projects, the teams its people belong to, and (for teams) the roster."""
    from app.models.participant import Participant
    from app.models.participant_member import ParticipantMember
    from app.models.project import Project

    participant = public_participants(db).filter_by(id=participant_id).first()
    if not participant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Participant not found")

    profiles = PublicProfiles(db)
    response = ParticipantDetailResponse(**profiles.participant(participant).model_dump())

    response.projects = [
        RelatedProject(id=p.id, title=p.title, status=p.status, track_id=p.track_id)
        for p in (
            db.query(Project)
            .filter(
                Project.proposed_by_participant_id == participant.id, Project.status != "rejected"
            )
            .order_by(Project.created_at)
            .all()
        )
    ]

    member_rows = get_team_members(db, participant.id)
    user_ids = [m.user_id for m in member_rows if m.user_id is not None]
    agent_ids = [m.agent_id for m in member_rows if m.agent_id is not None]
    if participant.type == "team":
        for m in member_rows:
            info = _member_public(db, m)
            if info is not None:
                response.members.append(info)
    elif (user_ids or agent_ids) and profiles.identified(participant):
        from sqlalchemy import or_

        # The teams this participant's people — or its agent credential —
        # belong to.
        membership_of_ours = []
        if user_ids:
            membership_of_ours.append(ParticipantMember.user_id.in_(user_ids))
        if agent_ids:
            membership_of_ours.append(ParticipantMember.agent_id.in_(agent_ids))
        rows = (
            db.query(Participant, ParticipantMember)
            .join(ParticipantMember, ParticipantMember.participant_id == Participant.id)
            .filter(
                or_(*membership_of_ours),
                Participant.type == "team",
                Participant.status == "active",
                Participant.id != participant.id,
            )
            .all()
        )
        seen: set[str] = set()
        for team, membership in rows:
            if team.id in seen:
                continue
            seen.add(team.id)
            response.teams.append(
                RelatedTeam(
                    id=team.id,
                    display_name=team.display_name,
                    role_in_team=membership.role_in_team,
                )
            )

    return response


# Team endpoints
@router.get("/teams", response_model=list[TeamPublicResponse])
def list_teams(db: Session = Depends(get_db)) -> list[TeamPublicResponse]:
    """Public team roster: every active team with its members by display
    name and role. No emails, no invite codes."""
    from app.models.participant import Participant

    event_id = get_event_id(db)
    teams = (
        db.query(Participant)
        .filter(
            Participant.event_id == event_id,
            Participant.type == "team",
            Participant.status == "active",
            Participant.is_waiting.is_(False),
        )
        .order_by(Participant.created_at)
        .all()
    )
    out: list[TeamPublicResponse] = []
    for team in teams:
        response = TeamPublicResponse.model_validate(team)
        for m in get_team_members(db, team.id):
            info = _member_public(db, m)
            if info is not None:
                response.members.append(info)
        out.append(response)
    return out


def _team_response(db: Session, team: Participant) -> TeamResponse:
    response = TeamResponse.model_validate(team)
    response.invite_code = team.invite_code or ""
    response.members = [
        info for m in get_team_members(db, team.id) if (info := _member_info(db, m)) is not None
    ]
    return response


@router.post("/teams", response_model=TeamResponse, status_code=status.HTTP_201_CREATED)
def create_team_endpoint(
    data: TeamCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    request_key: IdempotencyKey = None,
):
    """Create a new team or return a captain's existing receipt."""
    receipt = RequestReceipt.start(db, request_key, f"user:{current_user.id}", "team", data)
    if previous := receipt.replay(db, Participant):
        if not is_team_captain(db, current_user.id, previous.id):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Captain access required.")
        return _team_response(db, previous)
    _require_membership_open(db)
    event_id = get_event_id(db)
    
    try:
        team, _ = create_team(
            db, current_user, data.display_name, data.affiliation, data.links, event_id
        )
        receipt.record(db, team.id)
        log_action(db, "team.formed", actor_id=current_user.id,
                   target_type="participant", target_id=team.id,
                   metadata={"handle": team.display_name})
        db.commit()
        db.refresh(team)

        return _team_response(db, team)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post("/teams/join", response_model=TeamResponse)
def join_team_endpoint(
    invite_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Join a team using an invite code."""
    _require_membership_open(db)
    team = get_team_by_invite_code(db, invite_code)
    if not team:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid invite code or team not found",
        )
    
    try:
        join_team(db, current_user, team)
        log_action(db, "team.joined", actor_id=current_user.id,
                   target_type="participant", target_id=team.id,
                   metadata={"handle": team.display_name})
        db.commit()
        db.refresh(team)

        return _team_response(db, team)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post("/teams/{team_id}/agents", status_code=status.HTTP_201_CREATED)
def enlist_agent_endpoint(
    team_id: str,
    data: TeamAgentAdd,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Enlist an agent into a team. The caller must be a member of the team
    AND own the agent — consent travels with the credential. Admins may
    enlist any active agent anywhere. Removal goes through the ordinary
    captain-only member removal."""
    _require_mutable_roster(db, current_user)
    team = get_participant_by_id(db, team_id)
    if not team or team.type != "team":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    agent = db.get(Agent, data.agent_id)
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    if agent.status != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A revoked agent cannot join a team",
        )

    if current_user.role != "admin":
        if not is_team_member(db, current_user.id, team_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only team members can enlist an agent",
            )
        if agent.owner_user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only enlist an agent you own",
            )

    try:
        member = add_agent_to_team(db, agent.id, team)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    log_action(db, "team.agent_enlisted", actor_id=current_user.id,
               target_type="participant", target_id=team.id,
               metadata={"handle": team.display_name, "agent": agent.name})
    db.commit()
    return {"status": "success", "member_id": member.id}


@router.get("/teams/{team_id}/members")
def get_team_members_endpoint(
    team_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List team members (requires team membership)."""
    team = get_participant_by_id(db, team_id)
    if not team or team.type != "team":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    
    if not is_team_member(db, current_user.id, team_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only team members can view team members",
        )
    
    member_list = [
        info
        for m in get_team_members(db, team_id)
        if (info := _member_info(db, m)) is not None
    ]

    return {"team_id": team_id, "members": member_list}


@router.delete("/teams/{team_id}/members/{member_id}")
def remove_member_endpoint(
    team_id: str,
    member_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a team member. Captains and admins may remove anyone; the
    owner of an enlisted agent may pull their own agent's seat. Sealed for
    non-admins once the gates close."""
    _require_mutable_roster(db, current_user)
    team = get_participant_by_id(db, team_id)
    if not team or team.type != "team":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    member = (
        db.query(ParticipantMember)
        .filter(
            ParticipantMember.id == member_id,
            ParticipantMember.participant_id == team_id,
        )
        .first()
    )
    if member is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")

    allowed = current_user.role == "admin" or is_team_captain(db, current_user.id, team_id)
    if not allowed and member.agent_id is not None:
        agent = db.get(Agent, member.agent_id)
        allowed = agent is not None and agent.owner_user_id == current_user.id
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the team captain (or the agent's owner) can remove members",
        )

    if member.role_in_team == "captain":
        raise HTTPException(409, "Transfer the captaincy before removing this member.")
    remove_team_member(db, team_id, member_id)
    db.commit()

    return {"status": "success", "message": "Member removed"}


@router.post("/teams/{team_id}/leave")
def leave_team_endpoint(
    team_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Leave a team."""
    _require_membership_open(db)
    team = get_participant_by_id(db, team_id)
    if not team or team.type != "team":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    
    if not is_team_member(db, current_user.id, team_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this team",
        )
    
    if is_team_captain(db, current_user.id, team_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Captain must transfer leadership before leaving",
        )
    
    # Find and remove the member
    member = (
        db.query(ParticipantMember)
        .filter(
            ParticipantMember.participant_id == team_id,
            ParticipantMember.user_id == current_user.id,
        )
        .first()
    )
    if member:
        db.delete(member)
        db.commit()
    
    return {"status": "success", "message": "Left team"}


@router.post("/teams/{team_id}/captain")
def transfer_captain_endpoint(
    team_id: str,
    data: TeamCaptainTransfer,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Pass the captaincy to another human member of the team. Only the
    current captain (or an admin) may pass it; agents cannot hold it. This
    is what unblocks a captain who wants to leave."""
    _require_mutable_roster(db, current_user)
    team = get_participant_by_id(db, team_id)
    if not team or team.type != "team":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    if current_user.role != "admin" and not is_team_captain(db, current_user.id, team_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the team captain can pass the captaincy",
        )

    member = (
        db.query(ParticipantMember)
        .filter(
            ParticipantMember.id == data.member_id,
            ParticipantMember.participant_id == team_id,
        )
        .first()
    )
    if member is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    if member.user_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The captaincy can only pass to a human member",
        )
    if member.role_in_team == "captain":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That member already holds the captaincy",
        )

    for m in get_team_members(db, team_id):
        if m.role_in_team == "captain":
            m.role_in_team = "member"
    member.role_in_team = "captain"

    log_action(db, "team.captain_transferred", actor_id=current_user.id,
               target_type="participant", target_id=team.id,
               metadata={"handle": team.display_name})
    db.commit()
    return {"status": "success", "message": "Captaincy transferred"}


@router.post("/teams/{team_id}/regenerate-invite", response_model=TeamResponse)
def regenerate_invite_endpoint(
    team_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Regenerate team invite code (captain only)."""
    _require_membership_open(db)
    team = get_participant_by_id(db, team_id)
    if not team or team.type != "team":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    
    if not is_team_captain(db, current_user.id, team_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the team captain can regenerate the invite code",
        )
    
    try:
        regenerate_invite_code(db, team_id)
        db.commit()
        db.refresh(team)

        return _team_response(db, team)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


# Admin endpoints
@router.get("/admin/participants")
def admin_list_participants(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Admin: List all participants with full details."""
    participants = db.query(Participant).all()
    return {"participants": participants, "total": len(participants)}


@router.post("/admin/participants", response_model=ParticipantResponse, status_code=status.HTTP_201_CREATED)
def admin_create_participant(
    data: ParticipantCreate,
    user_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Create a walk-in record and log any exception to public registration."""
    event = event_for_write(db)
    if not is_gathering(event):
        raise HTTPException(409, "Admissions are locked.")
    event_id = event.id

    if user_id:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        try:
            participant = create_solo_participant(db, user, data, event_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    else:
        # Create without user link (for agents or special cases)
        participant = Participant(
            event_id=event_id,
            type=data.type,
            display_name=data.display_name,
            affiliation=data.affiliation,
            links_json=None if not data.links else str(data.links),
            status="active",
        )
        admit(db, participant)
        db.add(participant)
    db.flush()
    log_action(
        db,
        "participant.admitted",
        actor_id=current_user.id,
        target_type="participant",
        target_id=participant.id,
        metadata={"registration_override": not event_actions(db, event)["register"]},
    )
    db.commit()
    db.refresh(participant)
    return participant


@router.patch("/admin/participants/{participant_id}/status", response_model=ParticipantResponse)
def admin_update_participant_status(
    participant_id: str,
    data: ParticipantStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Admin: Update participant status (moderation)."""
    _require_mutable_roster(db, current_user)
    participant = get_participant_by_id(db, participant_id)
    if not participant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Participant not found")

    change_status(db, participant, data.status, current_user.id, "Keeper moderation")
    db.commit()
    db.refresh(participant)
    return participant


@router.post("/admin/teams/{team_id}/members")
def admin_add_member(
    team_id: str,
    user_id: str,
    role_in_team: str = Query("member", description="Role in team"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Admin: Add a user to a team, optionally as captain."""
    _require_membership_open(db)
    team = get_participant_by_id(db, team_id)
    if not team or team.type != "team":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    if role_in_team not in ("captain", "member"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="role_in_team must be 'captain' or 'member'",
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    try:
        member = join_team(db, user, team)
        if role_in_team == "captain":
            for old in get_team_members(db, team.id):
                if old.role_in_team == "captain":
                    old.role_in_team = "member"
        member.role_in_team = role_in_team
        log_action(
            db,
            "team.member_added",
            actor_id=current_user.id,
            target_type="participant",
            target_id=team.id,
            metadata={"user_id": user_id, "role": role_in_team},
        )
        db.commit()
        return {"status": "success", "member_id": member.id}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
