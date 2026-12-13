"""Opt-in jury and audience ballots."""

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import get_current_user, require_admin
from app.models.user import User
from app.schemas.awards import (
    Action,
    AdminAwards,
    AdminCategory,
    AwardDraft,
    Awards,
    Ballot,
    Vote,
    VoteReceipt,
)
from app.services import awards

router = APIRouter(prefix="/api/awards", tags=["scores"])
admin_router = APIRouter(prefix="/api/admin/awards", tags=["admin"])


@router.get("")
def list_awards(db: Session = Depends(get_db)) -> Awards:
    """List public categories and published winners only."""
    return awards.public_awards(db)


@router.get("/ballot")
def my_ballots(
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[Ballot]:
    """Show only the signed-in account's categories, eligible choices and own receipt."""
    response.headers["Cache-Control"] = "private, no-store"
    return awards.ballots(db, user)


@router.post("/{award_id}/votes", status_code=201)
def vote(
    award_id: str,
    body: Vote,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> VoteReceipt:
    """Cast one irrevocable vote per account per category while the event is frozen."""
    return awards.cast_vote(db, user, award_id, body.submission_id)


@admin_router.get("")
def manage_awards(
    response: Response,
    db: Session = Depends(get_db),
    _keeper: User = Depends(require_admin),
) -> AdminAwards:
    response.headers["Cache-Control"] = "private, no-store"
    return awards.admin_awards(db)


@admin_router.post("", status_code=201)
def create_award(
    body: AwardDraft,
    db: Session = Depends(get_db),
    keeper: User = Depends(require_admin),
) -> AdminCategory:
    """Prepare a private draft. Opening a ballot requires a separate action."""
    return awards.save_draft(db, keeper, body)


@admin_router.put("/{award_id}")
def update_award(
    award_id: str,
    body: AwardDraft,
    db: Session = Depends(get_db),
    keeper: User = Depends(require_admin),
) -> AdminCategory:
    return awards.save_draft(db, keeper, body, award_id)


@admin_router.post("/{award_id}/{action}")
def change_award_state(
    award_id: str,
    action: Action,
    db: Session = Depends(get_db),
    keeper: User = Depends(require_admin),
) -> AdminCategory:
    """Open nominations, close voting to fix the tally, or publish all tied winners."""
    return awards.transition(db, keeper, award_id, action)
