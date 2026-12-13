"""Allocate permanent public page links, including for existing content."""

import re
import unicodedata

import sqlalchemy as sa

from alembic import op

revision = "d6a258fb0392"
down_revision = "b91947d62ae0"
branch_labels = None
depends_on = None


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


def upgrade() -> None:
    db = op.get_bind()
    op.add_column("pages", sa.Column("slug", sa.String(), nullable=True))
    pages = db.execute(sa.text("SELECT id, title FROM pages ORDER BY created_at, id")).all()
    used = {page.id for page in pages}
    for page in pages:
        slug = available_slug(page.title, used)
        used.add(slug)
        db.execute(
            sa.text("UPDATE pages SET slug=:slug WHERE id=:id"), {"id": page.id, "slug": slug}
        )
    with op.batch_alter_table("pages") as batch:
        batch.alter_column("slug", existing_type=sa.String(), nullable=False)
        batch.create_unique_constraint("uq_pages_slug", ["slug"])


def downgrade() -> None:
    with op.batch_alter_table("pages") as batch:
        batch.drop_constraint("uq_pages_slug", type_="unique")
        batch.drop_column("slug")
