"""Phase CRUD — sub-phases within the event lifecycle."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.middleware.auth import require_admin
from app.models.phase import Phase
from app.models.user import User
from app.schemas.content import PhaseCreate, PhaseResponse, PhaseUpdate
from app.services.audit import log_action
from app.services.event import dump_config, event_for_write, load_config, utc

router = APIRouter(prefix="/api/phases", tags=["phases"])


@router.get("", response_model=list[PhaseResponse])
def list_phases(db: Session = Depends(get_db)) -> list[Phase]:
    return (
        db.query(Phase)
        .filter_by(event_id=settings.event_id)
        .order_by(Phase.starts_at.asc().nullslast(), Phase.created_at)
        .all()
    )


@router.post("", response_model=PhaseResponse, status_code=status.HTTP_201_CREATED)
def create_phase(
    body: PhaseCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Phase:
    if body.starts_at and body.ends_at and utc(body.ends_at) <= utc(body.starts_at):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "ends_at must be after starts_at")
    phase = Phase(
        event_id=settings.event_id,
        name=body.name,
        description=body.description,
        starts_at=utc(body.starts_at) if body.starts_at else None,
        ends_at=utc(body.ends_at) if body.ends_at else None,
        created_by_user_id=admin.id,
        modified_by_user_id=admin.id,
    )
    db.add(phase)
    db.commit()
    db.refresh(phase)
    return phase


@router.patch("/{phase_id}", response_model=PhaseResponse)
def update_phase(
    phase_id: str,
    body: PhaseUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Phase:
    event = event_for_write(db)
    phase = db.get(Phase, phase_id)
    if not phase or phase.event_id != event.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "phase not found")
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "no fields to update")
    starts = changes.get("starts_at", phase.starts_at)
    ends = changes.get("ends_at", phase.ends_at)
    if starts and ends and utc(ends) <= utc(starts):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "ends_at must be after starts_at")
    if "name" in changes and not changes["name"]:
        raise HTTPException(422, "A phase must have a name.")
    config = load_config(event)
    bound = [key for key, value in config["action_phases"].items() if value == phase.id]
    if bound and {"starts_at", "ends_at"} & changes.keys():
        if event.state not in {"DRAFT", "OPEN"}:
            raise HTTPException(409, "The activity schedule is locked.")
        if not starts and not ends:
            raise HTTPException(409, "Unbind the phase before removing both times.")
        if ((utc(starts) if starts else None), (utc(ends) if ends else None)) != (
            utc(phase.starts_at) if phase.starts_at else None,
            utc(phase.ends_at) if phase.ends_at else None,
        ):
            for key in bound:
                config.get("extensions", {}).pop(key, None)
            event.config_json = dump_config(config)
            log_action(
                db,
                "event.phase_updated",
                actor_id=admin.id,
                target_type="event",
                target_id=event.id,
                metadata={
                    "actions": bound,
                    "phase_id": phase.id,
                    "starts_at": utc(starts).isoformat() if starts else None,
                    "ends_at": utc(ends).isoformat() if ends else None,
                },
            )
    for field, value in changes.items():
        if field in {"starts_at", "ends_at"} and value:
            value = utc(value)
        setattr(phase, field, value)
    db.commit()
    db.refresh(phase)
    return phase


@router.delete("/{phase_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_phase(
    phase_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> None:
    event = event_for_write(db)
    phase = db.get(Phase, phase_id)
    if not phase or phase.event_id != event.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "phase not found")
    if phase_id in load_config(event)["action_phases"].values():
        raise HTTPException(409, "Remove this phase from activity scheduling first.")
    db.delete(phase)
    db.commit()
