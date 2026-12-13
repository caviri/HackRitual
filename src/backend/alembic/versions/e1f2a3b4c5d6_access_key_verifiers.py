"""Replace readable login keys with keyed verifiers.

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
"""

import sqlalchemy as sa

from alembic import op

revision = "e1f2a3b4c5d6"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.services.passwords import access_key_verifier

    db = op.get_bind()
    # Use the database Alembic actually opened, including during a restore.
    path = db.engine.url.database
    values = []
    seen = set()
    for user_id, password in db.execute(
        sa.text("SELECT id, access_password FROM users WHERE access_password IS NOT NULL")
    ):
        if not password.strip():
            continue
        verifier = access_key_verifier(password, db_path=path)
        if verifier in seen:
            raise RuntimeError(
                "Found duplicate access keys after normalization. "
                "Reissue the conflicting keys on the old version before upgrading."
            )
        seen.add(verifier)
        values.append({"id": user_id, "verifier": verifier})

    # Start with a write so SQLite also rolls back the DDL on failure.
    # Erase old cells in the table AND the unique index, including free space.
    db.exec_driver_sql("PRAGMA secure_delete = ON")
    db.execute(sa.text("UPDATE users SET access_password = NULL WHERE access_password IS NOT NULL"))
    op.drop_index("ix_users_access_password", table_name="users")
    op.alter_column("users", "access_password", new_column_name="access_key_verifier")
    if values:
        db.execute(sa.text("UPDATE users SET access_key_verifier=:verifier WHERE id=:id"), values)
    op.create_index("ix_users_access_key_verifier", "users", ["access_key_verifier"], unique=True)


def downgrade() -> None:
    db = op.get_bind()
    if db.execute(
        sa.text("SELECT 1 FROM users WHERE access_key_verifier IS NOT NULL LIMIT 1")
    ).first():
        raise RuntimeError("Access keys cannot be recovered. Restore a pre-upgrade backup instead.")
    op.drop_index("ix_users_access_key_verifier", table_name="users")
    op.alter_column("users", "access_key_verifier", new_column_name="access_password")
    op.create_index("ix_users_access_password", "users", ["access_password"], unique=True)
