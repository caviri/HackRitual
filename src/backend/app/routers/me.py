"""Portraits keep the source private and publish a processed PNG."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db, reserve_write
from app.middleware.actor import Actor, get_optional_actor
from app.middleware.auth import get_current_user
from app.middleware.uploads import IMAGE_TYPES, PORTRAIT_LIMIT, read_upload, validate_contents
from app.models.user import User
from app.schemas.auth import MeResponse, PublicationUpdate
from app.services import images as image_service
from app.services.audit import log_action
from app.services.profile import profile_response
from app.utils.files import is_public_image, new_uploads, storage_lock, storage_path

router = APIRouter(prefix="/api/me", tags=["me"])

portrait_router = APIRouter(include_in_schema=False)


@portrait_router.get("/uploads/portraits/{user_id}/{filename}")
def get_portrait(
    user_id: str,
    filename: str,
    db: Session = Depends(get_db),
    actor: Actor | None = Depends(get_optional_actor),
) -> FileResponse:
    """A copied portrait URL respects revocation, replacement and deletion."""
    path = f"portraits/{user_id}/{filename}"
    user = db.get(User, user_id)
    owner = actor and actor.user and actor.user.id == user_id
    if (
        not user
        or user.portrait_path != path
        or not is_public_image(path)
        or not (owner or (user.publish_portrait and user.status == "active"))
    ):
        raise HTTPException(404, "portrait not found")
    source = storage_path(settings.upload_dir, path)
    if not source.is_file():
        raise HTTPException(404, "portrait not found")
    return FileResponse(
        source, media_type="image/png", headers={"Cache-Control": "private, no-store"}
    )


@router.patch("/publication", response_model=MeResponse)
def update_publication(
    body: PublicationUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MeResponse:
    """Change either publication choice independently, including after the event."""
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, "Specify a publication preference.")
    reserve_write(db)
    db.refresh(user)
    for key, enabled in changes.items():
        setattr(user, key, enabled)
    log_action(
        db,
        "user.publication_changed",
        actor_id=user.id,
        target_type="user",
        target_id=user.id,
        metadata=changes,
    )
    db.commit()
    return profile_response(db, user)


def _process_and_save(
    user: User,
    db: Session,
    effect: image_service.ImageEffect,
    contrast: float,
    brightness: int,
    scale: float,
    new_original: bytes | None = None,
    suffix: str | None = None,
) -> MeResponse:
    with storage_lock:
        db.refresh(user)
        old_image = user.portrait_path
        old_source = user.portrait_original_path
        if new_original is not None:
            raw = new_original
        else:
            if not old_source:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "no portrait uploaded yet")
            source = storage_path(settings.private_upload_dir, old_source)
            if not source.is_file():
                raise HTTPException(status.HTTP_410_GONE, "previous portrait file is missing")
            with source.open("rb") as stream:
                raw = stream.read(PORTRAIT_LIMIT + 1)
            if len(raw) > PORTRAIT_LIMIT:
                raise HTTPException(413, "previous portrait exceeds the size limit")
            mime = next((k for k, v in IMAGE_TYPES.items() if source.suffix == f".{v}"), "")
            validate_contents(raw, mime)

        processed = image_service.process(
            raw, effect, contrast=contrast, brightness=brightness, scale=scale
        )
        # Use fresh names so failed writes and rollbacks preserve both old files.
        prefix = f"portraits/{user.id}"
        version = uuid.uuid4().hex
        with new_uploads() as write:
            if new_original is not None:
                original = f"{prefix}/original-{version}.{suffix}"
                write(storage_path(settings.private_upload_dir, original), raw)
                user.portrait_original_path = original
            public = f"{prefix}/processed-{version}.png"
            write(storage_path(settings.upload_dir, public), processed)
            user.portrait_path = public
            user.portrait_effect = effect
            user.portrait_contrast = contrast
            user.portrait_brightness = brightness
            user.portrait_scale = scale
            db.commit()
        if old_image:
            storage_path(settings.upload_dir, old_image).unlink(missing_ok=True)
        if old_source and new_original is not None:
            storage_path(settings.private_upload_dir, old_source).unlink(missing_ok=True)
        return profile_response(db, user)


@router.post("/portrait", response_model=MeResponse)
def upload_portrait(
    file: UploadFile = File(...),
    effect: Literal["none", "dither", "halftone"] = Form("dither"),
    contrast: float = Form(1.8, ge=0.5, le=3.0),
    brightness: int = Form(0, ge=-50, le=50),
    scale: float = Form(0.4, ge=0.1, le=1.0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MeResponse:
    raw = read_upload(file, PORTRAIT_LIMIT, IMAGE_TYPES)
    validate_contents(raw, file.content_type)
    return _process_and_save(
        user, db, effect, contrast, brightness, scale, raw, IMAGE_TYPES[file.content_type]
    )


@router.patch("/portrait", response_model=MeResponse)
def retune_portrait(
    effect: Literal["none", "dither", "halftone"] = Form(...),
    contrast: float = Form(..., ge=0.5, le=3.0),
    brightness: int = Form(..., ge=-50, le=50),
    scale: float = Form(..., ge=0.1, le=1.0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MeResponse:
    """Re-process the previously uploaded original with new parameters."""
    return _process_and_save(user, db, effect, contrast, brightness, scale)


@router.delete("/portrait", response_model=MeResponse)
def remove_portrait(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MeResponse:
    """Dispel the portrait and remove both files after the record is saved."""
    with storage_lock:
        db.refresh(user)
        public, original = user.portrait_path, user.portrait_original_path
        user.portrait_path = None
        user.portrait_original_path = None
        user.portrait_effect = None
        user.portrait_contrast = None
        user.portrait_brightness = None
        user.portrait_scale = None
        db.commit()
        if public:
            storage_path(settings.upload_dir, public).unlink(missing_ok=True)
        if original:
            storage_path(settings.private_upload_dir, original).unlink(missing_ok=True)
        return profile_response(db, user)
