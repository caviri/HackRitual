"""
Admin user management endpoints.

GET    /api/admin/users            — list all users (paginated, filterable)
GET    /api/admin/users/{id}       — get single user
PATCH  /api/admin/users/{id}/role  — change role
POST   /api/admin/users/{id}/regenerate-password — mint a fresh access password
POST   /api/admin/users/import-csv — bulk-create users from a CSV
DELETE /api/admin/users/{id}       — deactivate (soft-delete)
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db, reserve_write
from app.middleware.auth import require_admin
from app.schemas.users import (
    VALID_ROLES,
    CsvImportResponse,
    UpdateRoleInput,
    UserDetail,
    UserKeyIssued,
    UserListResponse,
)
from app.services.audit import log_action
from app.services.event import event_actions, event_for_write, is_gathering

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin/users", tags=["admin"])


def _get_user_or_404(user_id: str, db: Session):
    from app.models.user import User
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


def _active_admin_count(db: Session) -> int:
    from app.models.user import User
    return db.query(User).filter(User.role == "admin", User.status == "active").count()


# ------------------------------------------------------------------ #
# GET /api/admin/users
# ------------------------------------------------------------------ #

@router.get("", response_model=UserListResponse)
def list_users(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    role: str | None = Query(None),
    search: str | None = Query(None),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> UserListResponse:
    from app.models.user import User

    q = db.query(User)
    if role:
        q = q.filter(User.role == role)
    if search:
        q = q.filter(User.email.ilike(f"%{search}%"))

    total = q.count()
    users = q.order_by(User.created_at.desc()).offset((page - 1) * per_page).limit(per_page).all()

    # Explicitly access all attributes while session is open to avoid lazy-loading issues
    user_data = [
        UserDetail.model_validate(u)
        for u in users
    ]

    return UserListResponse(
        users=user_data,
        total=total,
        page=page,
        per_page=per_page,
    )


# ------------------------------------------------------------------ #
# GET /api/admin/users/{user_id}
# ------------------------------------------------------------------ #

@router.get("/{user_id}", response_model=UserDetail)
def get_user(
    user_id: str,
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> UserDetail:
    user = _get_user_or_404(user_id, db)
    # Explicitly access all attributes while session is open
    return UserDetail.model_validate(user)


# ------------------------------------------------------------------ #
# PATCH /api/admin/users/{user_id}/role
# ------------------------------------------------------------------ #

@router.patch("/{user_id}/role", response_model=UserDetail)
def update_role(
    user_id: str,
    data: UpdateRoleInput,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
) -> UserDetail:
    if data.role not in VALID_ROLES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"role must be one of {sorted(VALID_ROLES)}",
        )

    user = _get_user_or_404(user_id, db)

    if user.id == admin.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot change your own role")

    if user.role == "admin" and data.role != "admin" and _active_admin_count(db) <= 1:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot demote the last admin")

    old_role = user.role
    user.role = data.role
    log_action(db, "user.role_changed", actor_id=admin.id, target_type="user", target_id=user.id,
               metadata={"old_role": old_role, "new_role": data.role})
    db.commit()
    db.refresh(user)
    # Explicitly access all attributes while session is open
    return UserDetail.model_validate(user)


# ------------------------------------------------------------------ #
# DELETE /api/admin/users/{user_id}
# ------------------------------------------------------------------ #

@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def deactivate_user(
    user_id: str,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
) -> None:
    if user_id == admin.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot deactivate yourself")

    user = _get_user_or_404(user_id, db)

    if user.status == "inactive":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User is already inactive")

    if user.role == "admin" and _active_admin_count(db) <= 1:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot deactivate the last admin")

    user.status = "inactive"
    log_action(db, "user.deactivated", actor_id=admin.id, target_type="user", target_id=user.id)
    db.commit()
    # Participant cascade added in Step 05


# ------------------------------------------------------------------ #
# POST /api/admin/users/{user_id}/regenerate-password
# ------------------------------------------------------------------ #

@router.post("/{user_id}/regenerate-password", response_model=UserKeyIssued)
def regenerate_password(
    user_id: str,
    response: Response,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
) -> UserKeyIssued:
    """Replace a key immediately. Deliver the new key from this response."""
    from app.services.passwords import (
        access_key_verifier,
        generate_unique_password,
        recipient_is_waiting,
    )

    reserve_write(db)
    user = _get_user_or_404(user_id, db)
    password = generate_unique_password(db)
    user.access_key_verifier = access_key_verifier(password)
    result = UserKeyIssued(
        **UserDetail.model_validate(user).model_dump(),
        access_password=password,
        is_waiting=recipient_is_waiting(db, user.id),
    )
    log_action(db, "user.password_regenerated", actor_id=admin.id,
               target_type="user", target_id=user.id)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return result


# ------------------------------------------------------------------ #
# POST /api/admin/users/import-csv
# ------------------------------------------------------------------ #

@router.post("/import-csv", response_model=CsvImportResponse)
def import_users_csv(
    response: Response,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
) -> CsvImportResponse:
    """Bulk-create approved users. Deliver their keys from this response.

    Header: ``name,email,team,project`` (team/project optional). Rows sharing
    a team value are gathered into a team participant. Duplicates are skipped
    and reported; bad rows are collected as errors without aborting.
    """
    from app.middleware.uploads import CSV_LIMIT, read_upload
    from app.services.csv_import import CsvFormatError, import_csv

    raw = read_upload(
        file,
        CSV_LIMIT,
        {"text/csv", "text/plain", "application/vnd.ms-excel", "application/octet-stream"},
        invalid_size=422,
    )
    event = event_for_write(db)
    if not is_gathering(event):
        raise HTTPException(status.HTTP_409_CONFLICT, "The event has closed to new participants.")
    try:
        report = import_csv(
            db,
            raw,
            admin_id=admin.id,
            event_id=event.id,
            registration_override=not event_actions(db, event)["register"],
        )
    except CsvFormatError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    response.headers["Cache-Control"] = "no-store"
    return CsvImportResponse.model_validate(report, from_attributes=True)
