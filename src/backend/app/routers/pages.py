"""Content Page CRUD — admin-authored prose pages."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db, reserve_write
from app.middleware.actor import Actor, get_optional_actor
from app.middleware.auth import require_admin
from app.models.page import Page
from app.models.user import User
from app.schemas.content import PageCreate, PageResponse, PageUpdate
from app.services.pages import page_slug

router = APIRouter(prefix="/api/pages", tags=["pages"])
shell_router = APIRouter(include_in_schema=False)


@shell_router.get("/pages/{slug}/")
def page_shell(slug: str, request: Request, db: Session = Depends(get_db)) -> FileResponse:
    """Use one exported shell for new pages without rebuilding Next.js."""
    page = db.query(Page.id).filter_by(event_id=settings.event_id, slug=slug, visible=True).first()
    shell = Path(request.app.state.static_dir) / "pages" / "index.html"
    if page is None or not shell.is_file():
        raise HTTPException(404, "page not found")
    return FileResponse(shell, headers={"Cache-Control": "no-store"})


@router.get("", response_model=list[PageResponse])
def list_pages(
    visible_only: bool = False,
    actor: Actor | None = Depends(get_optional_actor),
    db: Session = Depends(get_db),
) -> list[Page]:
    q = db.query(Page).filter_by(event_id=settings.event_id)
    if visible_only or not (actor and actor.is_admin):
        q = q.filter(Page.visible.is_(True))
    return q.order_by(Page.order, Page.created_at).all()


@router.get("/{page_id}", response_model=PageResponse)
def get_page(
    page_id: str,
    db: Session = Depends(get_db),
    actor: Actor | None = Depends(get_optional_actor),
) -> Page:
    page = (
        db.query(Page)
        .filter(Page.event_id == settings.event_id, (Page.id == page_id) | (Page.slug == page_id))
        .first()
    )
    if not page or (not page.visible and not (actor and actor.is_admin)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "page not found")
    return page


@router.post("", response_model=PageResponse, status_code=status.HTTP_201_CREATED)
def create_page(
    body: PageCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Page:
    reserve_write(db)
    page = Page(
        event_id=settings.event_id,
        slug=page_slug(db, body.title),
        title=body.title,
        content=body.content,
        visible=body.visible,
        order=body.order,
        phase_id=body.phase_id,
        created_by_user_id=admin.id,
        modified_by_user_id=admin.id,
    )
    db.add(page)
    db.commit()
    db.refresh(page)
    return page


@router.patch("/{page_id}", response_model=PageResponse)
def update_page(
    page_id: str,
    body: PageUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> Page:
    page = db.get(Page, page_id)
    if not page:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "page not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is None and field != "phase_id":
            raise HTTPException(422, f"{field} cannot be null")
        setattr(page, field, value)
    page.modified_by_user_id = admin.id
    db.commit()
    db.refresh(page)
    return page


@router.delete("/{page_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_page(
    page_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> None:
    page = db.get(Page, page_id)
    if not page:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "page not found")
    db.delete(page)
    db.commit()
