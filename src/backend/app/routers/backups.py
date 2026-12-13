"""Keeper-only access to complete, private recovery snapshots."""

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.middleware.auth import require_admin
from app.middleware.demo_stage import require_primary_db
from app.services import backups
from app.services.recovery import BackupError

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/admin/backups",
    tags=["export"],
    dependencies=[Depends(require_primary_db), Depends(require_admin)],
)


class Backup(BaseModel):
    name: str
    created_at: datetime
    size_bytes: int
    download_url: str


class BackupStatus(BaseModel):
    backups: list[Backup]
    age_seconds: int | None
    interval_minutes: int
    retention: int
    scheduled: bool


@router.get("", response_model=BackupStatus)
def list_backups(response: Response) -> dict:
    """List completed snapshots, newest first. Age is null until the first success."""
    response.headers["Cache-Control"] = "private, no-store"
    return backups.backup_status()


@router.post("", status_code=201, response_model=Backup)
def take_backup() -> dict:
    """Save and verify a recovery snapshot in any event state."""
    try:
        return backups.create_backup()
    except backups.BackupBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except BackupError as exc:
        logger.exception("Manual backup failed")
        raise HTTPException(503, str(exc)) from exc


@router.get("/{name}/download")
def download_backup(name: str) -> FileResponse:
    """Download a private snapshot for storage off the event volume."""
    path = backups.backup_path(name)
    if path is None:
        raise HTTPException(404, "backup not found")
    return FileResponse(
        path,
        filename=path.name,
        media_type="application/zip",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )
