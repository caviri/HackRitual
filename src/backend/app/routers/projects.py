"""Project + Submission endpoints."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi import (
    File as FastAPIFile,
)
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.middleware.actor import Actor, get_current_actor, get_optional_actor
from app.middleware.auth import require_admin
from app.middleware.uploads import ATTACHMENT_LIMIT, read_upload, validate_contents
from app.models.file import File as FileModel
from app.models.participant import Participant
from app.models.project import Project
from app.models.submission import Submission
from app.models.user import User
from app.schemas.projects import (
    ProjectCreate,
    ProjectResponse,
    ProjectStatusUpdate,
    SubmissionCreate,
    SubmissionFileResponse,
    SubmissionListResponse,
    SubmissionResponse,
    SubmissionReview,
    SubmissionStatusUpdate,
    SubmissionUpdate,
)
from app.services import submissions as submission_rules
from app.services.audit import log_action
from app.services.event import event_actions, event_for_write, load_config
from app.services.publication import SubmissionAccess, visible_projects
from app.services.receipts import IdempotencyKey, RequestReceipt
from app.utils.files import (
    delete_upload,
    get_upload_path,
    is_public_image,
    new_uploads,
    save_upload,
    storage_lock,
)

router = APIRouter(prefix="/api/projects", tags=["projects"])


# ─── Projects ────────────────────────────────────────────────────────────────


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    track_id: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    db: Session = Depends(get_db),
    actor: Actor | None = Depends(get_optional_actor),
) -> list[Project]:
    q = visible_projects(db, actor)
    if track_id:
        q = q.filter(Project.track_id == track_id)
    if status_filter:
        q = q.filter(Project.status == status_filter)
    return q.order_by(Project.created_at.desc()).all()


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: str,
    db: Session = Depends(get_db),
    actor: Actor | None = Depends(get_optional_actor),
) -> Project:
    project = visible_projects(db, actor).filter_by(id=project_id).first()
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    return project


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    body: ProjectCreate,
    request_key: IdempotencyKey = None,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> Project:
    """Accepts both users and agents as proposers — but only on behalf of a
    participant the actor actually controls (or as the keeper)."""
    receipt = RequestReceipt.start(db, request_key, f"{actor.kind}:{actor.id}", "project", body)
    participant = db.get(Participant, body.proposed_by_participant_id)
    if not participant:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "unknown participant")
    if not actor.is_admin and participant.id not in submission_rules.participant_ids_for_actor(db, actor):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "you may only propose on behalf of your own participant",
        )
    if previous := receipt.replay(db, Project):
        return previous
    event = event_for_write(db)
    if participant.status != "active" or participant.is_waiting or participant.event_id != event.id:
        raise HTTPException(403, "Only confirmed, active participants can propose.")
    if not event_actions(db, event)["propose"]:
        raise HTTPException(409, "Project proposals are closed.")
    if actor.agent and load_config(event)["agent_policy"] != "allowed":
        raise HTTPException(403, "Agent proposals are disabled.")
    # created_by_user_id only meaningful for users; for agents, leave null and
    # rely on participant linkage to attribute provenance.
    actor_user_id = actor.user.id if actor.user else None
    project = Project(
        event_id=settings.event_id,
        track_id=body.track_id,
        proposed_by_participant_id=body.proposed_by_participant_id,
        title=body.title,
        description=body.description,
        image=body.image,
        status="proposed",
        created_by_user_id=actor_user_id,
        modified_by_user_id=actor_user_id,
    )
    db.add(project)
    db.flush()
    receipt.record(db, project.id)
    log_action(db, "project.proposed", actor_id=actor_user_id,
               target_type="project", target_id=project.id,
               metadata={"title": project.title})
    db.commit()
    db.refresh(project)
    return project


@router.patch("/{project_id}/status", response_model=ProjectResponse)
def update_project_status(
    project_id: str,
    body: ProjectStatusUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Project:
    if event_for_write(db).state in {"FINAL", "ARCHIVED"}:
        raise HTTPException(409, "Published projects are locked.")
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    project.status = body.status  # moderated by the keeper
    project.modified_by_user_id = admin.id
    log_action(db, f"project.{body.status}", actor_id=admin.id,
               target_type="project", target_id=project.id,
               metadata={"title": project.title})
    db.commit()
    db.refresh(project)
    return project


# ─── Submissions (versioned snapshots of work on a project) ──────────────────
# Mounted under the projects router so the URL space stays cohesive.


submissions_router = APIRouter(prefix="/api/submissions", tags=["submissions"])


@submissions_router.get("", response_model=list[SubmissionResponse])
def list_submissions(
    project_id: str | None = Query(None),
    participant_id: str | None = Query(None),
    db: Session = Depends(get_db),
    actor: Actor | None = Depends(get_optional_actor),
) -> list[SubmissionResponse]:
    access = SubmissionAccess.for_actor(db, actor)
    q = access.query()
    if project_id:
        q = q.filter(Submission.project_id == project_id)
    if participant_id:
        q = q.filter(Submission.participant_id == participant_id)
    return [access.response(sub) for sub in q.order_by(Submission.modified_at.desc())]


# Declared before "/{submission_id}" so the literal path wins the match.
@submissions_router.get("/mine", response_model=list[SubmissionResponse])
def list_my_submissions(
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> list[Submission]:
    """All submissions belonging to the current actor's participant(s)."""
    owned = submission_rules.participant_ids_for_actor(db, actor)
    if not owned:
        return []
    return (
        db.query(Submission)
        .filter(Submission.participant_id.in_(owned))
        .order_by(Submission.modified_at.desc())
        .all()
    )


@submissions_router.get("/{submission_id}", response_model=SubmissionResponse)
def get_submission(
    submission_id: str,
    db: Session = Depends(get_db),
    actor: Actor | None = Depends(get_optional_actor),
) -> SubmissionResponse:
    access = SubmissionAccess.for_actor(db, actor)
    return access.response(access.get(submission_id))


@submissions_router.post(
    "",
    response_model=SubmissionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_submission(
    body: SubmissionCreate,
    request_key: IdempotencyKey = None,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> Submission:
    """Submit one new draft as a member of a participant or as an agent."""
    receipt = RequestReceipt.start(db, request_key, f"{actor.kind}:{actor.id}", "submission", body)
    return submission_rules.offer(db, actor, body, receipt)


@submissions_router.patch("/{submission_id}", response_model=SubmissionResponse)
def update_submission(
    submission_id: str,
    body: SubmissionUpdate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> Submission:
    event = submission_rules.require_open(db)
    sub = _require_submission(db, submission_id)
    submission_rules.require_eligible(db, actor, sub, event)
    changes = body.model_dump(exclude_unset=True)
    # require_open has reserved the writer slot. A teammate cannot change
    # the reviewed text or files between this comparison and the commit.
    expected = changes.pop("expected_revision", None)
    if expected is not None:
        if expected != _review(db, sub).revision:
            raise HTTPException(409, "This submission changed. Review it again before continuing.")
        if body.status == "final" and len(changes) != 1:
            raise HTTPException(422, "Save edits separately and review them before hand-in.")
    if not changes or ("status" in changes and body.status is None):
        raise HTTPException(422, "Specify valid submission changes.")
    if sub.status != "draft" and changes != {"status": "withdrawn"}:
        raise HTTPException(409, "Only a draft can be edited.")
    if body.status == "withdrawn" and len(changes) > 1:
        raise HTTPException(409, "Withdraw without changing the submission.")
    user_id = actor.user.id if actor.user else None
    changes.pop("status", None)
    for field, value in changes.items():
        setattr(sub, field, value)
    sub.modified_by_user_id = user_id
    if body.status == "final":
        submission_rules.finalize(db, sub, user_id)
    elif body.status == "withdrawn":
        submission_rules.withdraw(db, sub, user_id)
    db.commit()
    db.refresh(sub)
    return sub


@submissions_router.post(
    "/{submission_id}/withdraw", response_model=SubmissionResponse
)
def withdraw_submission(
    submission_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> Submission:
    """Withdraw a submission. Owner only, and only while the event is OPEN."""
    event = submission_rules.require_open(db)
    sub = _require_submission(db, submission_id)
    submission_rules.require_eligible(db, actor, sub, event)
    submission_rules.withdraw(db, sub, actor.user.id if actor.user else None)
    db.commit()
    db.refresh(sub)
    return sub


# ─── Submission files (controlled upload + download) ─────────────────────────
# Attachments and public plates share metadata but have separate storage roots.

ALLOWED_FILE_MIME = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "application/zip",
    "application/json",
    "application/pdf",
    "text/plain",
    "text/markdown",
    "text/csv",
}
MAX_FILE_BYTES = ATTACHMENT_LIMIT


def _original_name(path: str) -> str:
    """Recover the client filename from a stored path (`<uuid>_<name>`)."""
    stored = path.replace("\\", "/").rsplit("/", 1)[-1]
    return stored.split("_", 1)[-1] if "_" in stored else stored


def _file_response(row: FileModel) -> SubmissionFileResponse:
    return SubmissionFileResponse(
        id=row.id,
        is_public=is_public_image(row.path),
        submission_id=row.submission_id,
        filename=_original_name(row.path),
        mime_type=row.mime_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        created_at=row.created_at,
    )


def _require_submission(db: Session, submission_id: str) -> Submission:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "submission not found")
    return sub


def _file_list(db: Session, submission_id: str) -> list[SubmissionFileResponse]:
    rows = (
        db.query(FileModel)
        .filter(FileModel.submission_id == submission_id)
        .order_by(FileModel.created_at, FileModel.id)
        .all()
    )
    return [_file_response(r) for r in rows]


def _review(db: Session, sub: Submission) -> SubmissionReview:
    return SubmissionReview(
        submission=SubmissionResponse.model_validate(sub), files=_file_list(db, sub.id)
    )


@submissions_router.get("/{submission_id}/review", response_model=SubmissionReview)
def review_submission(
    submission_id: str,
    response: Response,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> SubmissionReview:
    """Review the version and attachments. Pass revision as expected_revision on PATCH."""
    sub = _require_submission(db, submission_id)
    submission_rules.assert_can_act_on(db, actor, sub)
    response.headers["Cache-Control"] = "private, no-store"
    return _review(db, sub)


@submissions_router.get(
    "/{submission_id}/files", response_model=list[SubmissionFileResponse]
)
def list_submission_files(
    submission_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> list[SubmissionFileResponse]:
    """Filenames and checksums are visible to the submission's owners and admins."""
    submission_rules.assert_can_act_on(db, actor, _require_submission(db, submission_id))
    return _file_list(db, submission_id)


@submissions_router.post(
    "/{submission_id}/files",
    response_model=SubmissionFileResponse,
    status_code=status.HTTP_201_CREATED,
)
def attach_submission_file(
    submission_id: str,
    file: UploadFile = FastAPIFile(...),
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> SubmissionFileResponse:
    """Attach a file to a submission. Owner/admin only, while the event is OPEN."""
    sub = _require_submission(db, submission_id)
    submission_rules.assert_can_act_on(db, actor, sub)
    raw = read_upload(file, MAX_FILE_BYTES, ALLOWED_FILE_MIME)
    validate_contents(raw, file.content_type)
    with storage_lock, new_uploads() as write:
        submission_rules.require_editable(db, actor, sub)
        meta = save_upload(
            raw,
            file.filename or "file",
            file.content_type,
            sub.id,
            sub.participant_id,
            sub.event_id,
            write=write,
        )
        row = FileModel(**meta)
        db.add(row)
        db.commit()
    db.refresh(row)
    return _file_response(row)


@submissions_router.get("/{submission_id}/files/{file_id}")
def download_submission_file(
    submission_id: str,
    file_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> FileResponse:
    """Stream a file. Controlled — owner or admin only, never the static mount."""
    sub = _require_submission(db, submission_id)
    submission_rules.assert_can_act_on(db, actor, sub)
    row = db.get(FileModel, file_id)
    if not row or row.submission_id != submission_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
    abs_path = get_upload_path(row.path)
    if not abs_path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "file missing from storage")
    return FileResponse(
        str(abs_path),
        media_type=row.mime_type,
        filename=_original_name(row.path),
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@submissions_router.delete(
    "/{submission_id}/files/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
def delete_submission_file(
    submission_id: str,
    file_id: str,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_current_actor),
) -> None:
    """Remove an attached file. Owner/admin only, while the event is OPEN."""
    sub = _require_submission(db, submission_id)
    submission_rules.assert_can_act_on(db, actor, sub)
    with storage_lock:
        submission_rules.require_editable(db, actor, sub)
        row = db.get(FileModel, file_id)
        if not row or row.submission_id != submission_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "file not found")
        path = row.path
        db.delete(row)
        db.commit()
        # Legacy identical plates may still share one content-addressed path.
        if db.query(FileModel.id).filter_by(path=path).first() is None:
            delete_upload(path)


# ─── Admin submission management ─────────────────────────────────────────────

admin_submissions_router = APIRouter(
    prefix="/api/admin/submissions", tags=["submissions"]
)


@admin_submissions_router.get("", response_model=SubmissionListResponse)
def admin_list_submissions(
    participant_id: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> SubmissionListResponse:
    q = db.query(Submission)
    if participant_id:
        q = q.filter(Submission.participant_id == participant_id)
    if status_filter:
        q = q.filter(Submission.status == status_filter)
    total = q.count()
    rows = (
        q.order_by(Submission.modified_at.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    pages = (total + per_page - 1) // per_page
    return SubmissionListResponse(
        submissions=[SubmissionResponse.model_validate(r) for r in rows],
        total=total,
        page=page,
        per_page=per_page,
        pages=pages,
    )


@admin_submissions_router.get("/{submission_id}", response_model=SubmissionResponse)
def admin_get_submission(
    submission_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Submission:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "submission not found")
    return sub


@admin_submissions_router.patch(
    "/{submission_id}/status", response_model=SubmissionResponse
)
def admin_update_submission_status(
    submission_id: str,
    body: SubmissionStatusUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Submission:
    """Admin moderation — change status (e.g. disqualify) with an audit trail."""
    submission_rules.require_open(db)
    sub = _require_submission(db, submission_id)
    previous = sub.status
    if previous == body.status:
        return sub
    if previous == "withdrawn":
        submission_rules.enforce_submission_limit(db, sub.participant_id)
    if body.status == "final":
        submission_rules.finalize(db, sub, admin.id)
    elif body.status == "withdrawn":
        submission_rules.withdraw(db, sub, admin.id)
    else:
        sub.status = body.status
    sub.modified_by_user_id = admin.id
    log_action(
        db,
        "submission.status_changed",
        actor_id=admin.id,
        target_type="submission",
        target_id=sub.id,
        metadata={"from": previous, "to": body.status, "reason": body.reason},
    )
    db.commit()
    db.refresh(sub)
    return sub
