"""Stable page links. Only initial creation uses the title."""

import re
import unicodedata

from sqlalchemy.orm import Session

from app.models.page import Page


def slug_base(title: str) -> str:
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"^(the|a few|a|an)\s+", "", text.strip())
    return re.sub(r"[^a-z0-9]+", "-", text)[:80].strip("-") or "page"


def available_slug(title: str, used: set[str]) -> str:
    base = slug_base(title)
    slug = base
    counter = 2
    while slug in used:
        slug = f"{base}-{counter}"
        counter += 1
    return slug


def page_slug(db: Session, title: str) -> str:
    used = {value for row in db.query(Page.id, Page.slug) for value in row}
    return available_slug(title, used)
