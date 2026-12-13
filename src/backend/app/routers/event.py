"""
Singleton Event endpoints.

- Public: read the event and its current state/config.
- Admin: advance the state machine, edit configuration, read the history.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.middleware.auth import require_admin
from app.models.audit_log import AuditLog
from app.models.event import Event
from app.models.user import User
from app.schemas.event import (
    AuditEntry,
    DeadlineExtension,
    EventConfig,
    EventConfigUpdate,
    EventMetaUpdate,
    EventResponse,
    StateTransitionRequest,
    StateTransitionResponse,
)
from app.services.audit import log_action
from app.services.capacity import fill_seats, validate_capacities
from app.services.event import (
    CONFIG_EDITABLE_STATES,
    LOCKED_AFTER_OPEN,
    action_windows,
    dump_config,
    event_actions,
    event_for_write,
    get_event,
    is_gathering,
    load_config,
    update_action_phases,
    utc,
    validate_transition,
)
from app.services.task_queue import has_pending_scores

# Public read lives under /api; admin controls under /api/admin/event.
public_router = APIRouter(prefix="/api", tags=["event"])
admin_router = APIRouter(prefix="/api/admin/event", tags=["event"])


def _to_response(db: Session, event: Event) -> EventResponse:
    windows = action_windows(db, event)
    return EventResponse(
        id=event.id,
        title=event.title,
        type=event.type,
        state=event.state,
        start=utc(event.start_at),
        end=utc(event.end_at),
        auto_transitions=settings.auto_transitions,
        actions=event_actions(db, event, windows=windows),
        action_windows=windows,
        config=EventConfig(**load_config(event)),
    )


# --------------------------------------------------------------------------- #
# Public
# --------------------------------------------------------------------------- #
@public_router.get("/event", response_model=EventResponse)
def get_event_info(db: Session = Depends(get_db)) -> EventResponse:
    return _to_response(db, get_event(db))


# --------------------------------------------------------------------------- #
# Admin — state machine
# --------------------------------------------------------------------------- #
@admin_router.post("/state", response_model=StateTransitionResponse)
def transition_state(
    body: StateTransitionRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> StateTransitionResponse:
    event = event_for_write(db)
    previous = event.state
    validate_transition(previous, body.state, confirm=body.confirm)

    if body.state == "FINAL" and has_pending_scores(db, event.id):
        raise HTTPException(409, "Wait for queued scoring jobs to finish before locking results.")
    event.state = body.state
    now = datetime.now(UTC)
    event.updated_at = now
    log_action(
        db,
        "event.transition",
        actor_id=admin.id,
        target_type="event",
        target_id=event.id,
        metadata={
            "from": previous,
            "to": body.state,
            "reason": body.reason,
            "by": admin.email,
        },
    )
    db.commit()

    return StateTransitionResponse(
        id=event.id,
        state=event.state,
        previous_state=previous,
        transitioned_at=now,
        transitioned_by=admin.email,
    )


# --------------------------------------------------------------------------- #
# Admin — identity (title, type, dates)
# --------------------------------------------------------------------------- #
@admin_router.patch("/meta", response_model=EventResponse)
def update_meta(
    body: EventMetaUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> EventResponse:
    """Edit the event's title, type, and start/end dates.

    The env vars only seed these on first boot; afterwards this endpoint
    owns them. Editable in any state — renaming the rite is never destructive.
    """
    event = event_for_write(db)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "no fields to update")

    if any(v is None or isinstance(v, str) and not v.strip() for v in changes.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "event fields cannot be empty")
    start = utc(changes.get("start", event.start_at))
    end = utc(changes.get("end", event.end_at))
    if end <= start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "end must be after start")

    if "title" in changes:
        event.title = changes["title"].strip()
    if "type" in changes:
        event.type = changes["type"].strip()
    if "start" in changes:
        event.start_at = start
    if "end" in changes:
        event.end_at = end
    event.updated_at = datetime.now(UTC)

    log_action(
        db,
        "event.meta_updated",
        actor_id=admin.id,
        target_type="event",
        target_id=event.id,
        metadata={"fields": sorted(changes.keys())},
    )
    db.commit()
    db.refresh(event)
    return _to_response(db, event)


# --------------------------------------------------------------------------- #
# Admin — configuration
# --------------------------------------------------------------------------- #
@admin_router.patch("/config", response_model=EventResponse)
def update_config(
    body: EventConfigUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> EventResponse:
    event = event_for_write(db)
    if event.state not in CONFIG_EDITABLE_STATES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"configuration is frozen while event is {event.state}; "
            f"editable only in {' or '.join(sorted(CONFIG_EDITABLE_STATES))}",
        )

    changes = body.model_dump(exclude_unset=True)

    if any(value is None for value in changes.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "config fields cannot be null")

    # Some fields lock once the gates have opened.
    if event.state == "OPEN":
        locked = LOCKED_AFTER_OPEN & changes.keys()
        if locked:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"cannot change {', '.join(sorted(locked))} after the event is OPEN",
            )

    validate_capacities(db, event, changes)
    config = load_config(event)
    if "action_phases" in changes:
        update_action_phases(db, event, config, changes["action_phases"])
    config.update(changes)
    event.config_json = dump_config(config)
    if "event_capacity" in changes:
        fill_seats(db, event, actor_id=admin.id)
    event.updated_at = datetime.now(UTC)
    log_action(
        db,
        "event.config_updated",
        actor_id=admin.id,
        target_type="event",
        target_id=event.id,
        metadata={"fields": sorted(changes.keys())},
    )
    db.commit()
    db.refresh(event)
    return _to_response(db, event)


# --------------------------------------------------------------------------- #
# Admin — history
# --------------------------------------------------------------------------- #
@admin_router.post("/extend", response_model=EventResponse)
def extend_deadline(
    body: DeadlineExtension,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> EventResponse:
    """Grant a reasoned extension for one activity, leaving other gates intact."""
    event = event_for_write(db)
    now = datetime.now(UTC)
    if not is_gathering(event, now):
        raise HTTPException(409, "The event is closed.")
    window = action_windows(db, event).get(body.action)
    if not window or not window.ends_at:
        raise HTTPException(422, "Assign a phase with an end time first.")
    until = utc(body.until)
    previous = window.extended_until or window.ends_at
    if until <= max(previous, now):
        raise HTTPException(422, "Choose a future time after the existing deadline.")
    if settings.auto_transitions and until > utc(event.end_at):
        raise HTTPException(422, "An extension cannot outlast automatic freezing.")
    config = load_config(event)
    config.setdefault("extensions", {})[body.action] = until.isoformat()
    event.config_json = dump_config(config)
    log_action(
        db,
        "event.deadline_extended",
        actor_id=admin.id,
        target_type="event",
        target_id=event.id,
        metadata={
            "action": body.action,
            "from": previous.isoformat(),
            "until": until.isoformat(),
            "phase_id": window.phase_id,
            "reason": body.reason,
        },
    )
    db.commit()
    return _to_response(db, event)


@admin_router.get("/audit", response_model=list[AuditEntry])
def get_audit(
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> list[AuditEntry]:
    event = get_event(db)
    rows = (
        db.query(AuditLog)
        .filter(
            AuditLog.target_type == "event",
            AuditLog.target_id == event.id,
            AuditLog.action.in_(
                [
                    "event.transition",
                    "event.config_updated",
                    "event.deadline_extended",
                    "event.phase_updated",
                ]
            ),
        )
        .order_by(AuditLog.created_at.desc())
        .all()
    )
    entries: list[AuditEntry] = []
    for row in rows:
        metadata = None
        if row.metadata_json:
            try:
                metadata = json.loads(row.metadata_json)
            except (ValueError, TypeError):
                metadata = None
        entries.append(
            AuditEntry(
                id=row.id,
                action=row.action,
                actor_user_id=row.actor_user_id,
                target_type=row.target_type,
                target_id=row.target_id,
                metadata=metadata,
                created_at=row.created_at,
            )
        )
    return entries
