"""
Application endpoints — the petition desk.

Public:
  POST /api/applications                      file an application (anonymous)

Admin:
  GET  /api/admin/applications                list, filterable by status
  POST /api/admin/applications/{id}/approve   create user + access password
  POST /api/admin/applications/{id}/reject    decline
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import require_admin
from app.models.application import Application
from app.models.user import User
from app.routers import application_questions
from app.schemas.applications import (
    ApplicationApprovedResponse,
    ApplicationCreate,
    ApplicationCreatedResponse,
    ApplicationListResponse,
    ApplicationOut,
    ApplicationUserOut,
    IssuedApplicationUser,
)
from app.services import applications as app_svc
from app.services.event import event_for_write, is_gathering, require_registration
from app.services.passwords import recipient_is_waiting
from app.services.receipts import IdempotencyKey, RequestReceipt

logger = logging.getLogger(__name__)

public_router = APIRouter(prefix="/api/applications", tags=["applications"])
admin_router = APIRouter(prefix="/api/admin/applications", tags=["applications"])
public_router.include_router(application_questions.public_router)
admin_router.include_router(application_questions.admin_router)

_VALID_STATUSES = ("pending", "approved", "rejected")


def _to_out(application: Application, db: Session) -> ApplicationOut:
    result = ApplicationOut.model_validate(application, from_attributes=True)
    if application.user_id:
        u = db.get(User, application.user_id)
        if u:
            result.user = ApplicationUserOut.model_validate(u)
    return result


# ------------------------------------------------------------------ #
# Public — file an application
# ------------------------------------------------------------------ #

@public_router.post(
    "", response_model=ApplicationCreatedResponse, status_code=status.HTTP_201_CREATED
)
def submit_application(
    body: ApplicationCreate,
    request: Request,
    db: Session = Depends(get_db),
    request_key: IdempotencyKey = None,
) -> ApplicationCreatedResponse:
    """File a request to join the event. The organizers review it by hand;
    if approved, your access key arrives from them directly."""
    receipt = RequestReceipt.start(db, request_key, "public", "application", body)
    if previous := receipt.replay(db, Application):
        return ApplicationCreatedResponse(id=previous.id, status="pending")
    require_registration(db)
    try:
        application = app_svc.create_application(db, body)
    except app_svc.InvalidAnswer as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except app_svc.ApplicationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    from app.services.audit import log_action

    receipt.record(db, application.id)
    log_action(db, "application.received", target_type="application",
               target_id=application.id, metadata={"name": application.name})
    db.commit()
    return ApplicationCreatedResponse(id=application.id, status=application.status)


# ------------------------------------------------------------------ #
# Admin — review queue
# ------------------------------------------------------------------ #

@admin_router.get("", response_model=ApplicationListResponse)
def list_applications(
    response: Response,
    status_filter: str | None = Query(None, alias="status"),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> ApplicationListResponse:
    if status_filter and status_filter not in _VALID_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"status must be one of {_VALID_STATUSES}",
        )

    response.headers["Cache-Control"] = "no-store"
    return _review(db, status_filter)


@admin_router.get("/export")
def export_applications(
    response: Response,
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> ApplicationListResponse:
    """Download private applications, including each original question list."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Disposition"] = 'attachment; filename="applications.json"'
    return _review(db)


def _review(db: Session, status_filter: str | None = None) -> ApplicationListResponse:
    q = db.query(Application)
    if status_filter:
        q = q.filter(Application.status == status_filter)
    rows = q.order_by(Application.created_at.desc()).all()

    counts = {s: 0 for s in _VALID_STATUSES}
    for s, n in (
        db.query(Application.status, func.count(Application.id))
        .group_by(Application.status)
        .all()
    ):
        counts[s] = n

    return ApplicationListResponse(
        applications=[_to_out(a, db) for a in rows],
        total=len(rows),
        counts=counts,
    )


def _get_application_or_404(application_id: str, db: Session) -> Application:
    application = db.get(Application, application_id)
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    return application


@admin_router.post("/{application_id}/approve", response_model=ApplicationApprovedResponse)
def approve(
    application_id: str,
    response: Response,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
) -> ApplicationApprovedResponse:
    """Approve a pending petition. Deliver the access key from this response."""
    if not is_gathering(event_for_write(db)):
        raise HTTPException(status.HTTP_409_CONFLICT, "The event has closed to new participants.")
    application = _get_application_or_404(application_id, db)
    try:
        user, password = app_svc.approve_application(db, application, decided_by=admin.id)
    except app_svc.ApplicationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    result = ApplicationApprovedResponse(
        **ApplicationOut.model_validate(application, from_attributes=True).model_dump(
            exclude={"user"}
        ),
        user=IssuedApplicationUser(
            **ApplicationUserOut.model_validate(user).model_dump(),
            access_password=password,
            is_waiting=recipient_is_waiting(db, user.id),
        ),
    )
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


@admin_router.post("/{application_id}/reject", response_model=ApplicationOut)
def reject(
    application_id: str,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
) -> ApplicationOut:
    event_for_write(db)
    application = _get_application_or_404(application_id, db)
    try:
        app_svc.reject_application(db, application, decided_by=admin.id)
    except app_svc.ApplicationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    db.commit()
    db.refresh(application)
    return _to_out(application, db)
