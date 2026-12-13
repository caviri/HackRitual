"""Authorized submission plates become public only after PNG re-encoding."""

from __future__ import annotations

import hashlib
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.middleware.actor import Actor
from app.middleware.auth import get_current_user
from app.middleware.uploads import IMAGE_LIMIT, IMAGE_TYPES, read_upload, validate_contents
from app.models.file import File as FileModel
from app.models.submission import Submission
from app.models.user import User
from app.schemas.uploads import UploadResponse
from app.services import images as image_service
from app.services.event import event_actions, get_event
from app.services.submissions import assert_can_act_on, require_editable
from app.utils.files import new_uploads, storage_lock, storage_path

router = APIRouter(prefix="/api/uploads", tags=["uploads"])


def _sanitise_segment(s: str) -> str:
    keep = [c for c in s if c.isalnum() or c in ("-", "_")]
    return "".join(keep) or "unnamed"


@router.post("", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
def upload_image(
    file: UploadFile = File(...),
    submission_id: str = Form(...),
    participant_id: str = Form(...),
    effect: Literal["none", "dither", "halftone"] = Form("dither"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UploadResponse:
    submission = db.get(Submission, submission_id)
    if submission is None or submission.participant_id != participant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "submission not found")
    assert_can_act_on(db, Actor(user=user), submission)
    # Reject sealed work before decoding. Recheck under the SQLite write
    # lock after image processing, in case the deadline passed meanwhile.
    if not event_actions(db, get_event(db))["submit"] or submission.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an open draft can accept images.")
    raw = read_upload(file, IMAGE_LIMIT, IMAGE_TYPES)
    validate_contents(raw, file.content_type)
    processed = image_service.process(raw, effect)
    relative = "/".join(
        _sanitise_segment(value) for value in (settings.event_id, participant_id, submission_id)
    )
    path = f"{relative}/{uuid.uuid4().hex}.png"
    row = FileModel(
        submission_id=submission_id,
        path=path,
        mime_type="image/png",
        size_bytes=len(processed),
        sha256=hashlib.sha256(processed).hexdigest(),
    )
    with storage_lock, new_uploads() as write:
        require_editable(db, Actor(user=user), submission)
        write(storage_path(settings.upload_dir, path), processed)
        db.add(row)
        db.commit()
    db.refresh(row)

    return UploadResponse(
        id=row.id,
        submission_id=submission_id,
        path=path,
        url=f"/uploads/{path}",
        mime_type=row.mime_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        effect=effect,
        created_at=row.created_at,
    )
