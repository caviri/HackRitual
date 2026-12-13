"""Return the same signed-in profile after login, consent or portrait changes."""

from sqlalchemy.orm import Session

from app.config import settings
from app.models.participant import Participant
from app.models.participant_member import ParticipantMember
from app.models.user import User
from app.schemas.auth import MeResponse, PortraitInfo


def profile_response(db: Session, user: User) -> MeResponse:
    portrait = None
    if user.portrait_path:
        portrait = PortraitInfo(
            url=f"/uploads/{user.portrait_path}",
            effect=user.portrait_effect,
            contrast=user.portrait_contrast,
            brightness=user.portrait_brightness,
            scale=user.portrait_scale,
        )

    memberships = (
        db.query(Participant, ParticipantMember.role_in_team)
        .join(ParticipantMember, ParticipantMember.participant_id == Participant.id)
        .filter(
            Participant.event_id == settings.event_id,
            ParticipantMember.user_id == user.id,
            Participant.status == "active",
        )
        .order_by(Participant.type, Participant.created_at, Participant.id)
        .all()
    )
    profiles = [
        {
            "id": p.id,
            "display_name": p.display_name,
            "type": p.type,
            "status": p.status,
            "is_waiting": bool(p.is_waiting),
            "affiliation": p.affiliation,
            "role_in_team": role,
        }
        for p, role in memberships
    ]
    return MeResponse(
        id=user.id,
        email=user.email,
        role=user.role,
        display_name=user.display_name,
        publish_profile=user.publish_profile,
        publish_portrait=user.publish_portrait,
        participant=profiles[0] if profiles else None,
        participants=profiles,
        portrait=portrait,
    )
