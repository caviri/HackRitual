"""The public question list and keeper-only editor."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import require_admin
from app.schemas.applications import ApplicationQuestion, ApplicationQuestionsUpdate
from app.services import applications
from app.services.event import event_for_write, is_gathering

public_router = APIRouter()
admin_router = APIRouter()


@public_router.get("/questions")
def get_questions(response: Response, db: Session = Depends(get_db)) -> list[ApplicationQuestion]:
    """Return the current questions, or an empty list for the short form."""
    response.headers["Cache-Control"] = "no-store"
    return applications.current_questions(db)


@admin_router.put("/questions")
def update_questions(
    body: ApplicationQuestionsUpdate,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
) -> list[ApplicationQuestion]:
    """Change future forms without touching any filed answers."""
    if not is_gathering(event_for_write(db)):
        raise HTTPException(status.HTTP_409_CONFLICT, "The application form is sealed.")
    try:
        applications.replace_questions(db, body, admin.id)
    except applications.ApplicationError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return body.questions
