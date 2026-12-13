"""Fresh deployments and upgrades must match the ORM used by the tests."""

from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from alembic import command


@pytest.fixture
def migration(tmp_path, monkeypatch):
    path = tmp_path / "upgrade.db"
    monkeypatch.setenv("DB_PATH", str(path))
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "alembic"))
    engine = create_engine(f"sqlite:///{path}")
    try:
        yield config, engine
    finally:
        engine.dispose()


def test_head_matches_orm(migration):
    from app.database import Base

    config, engine = migration
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
        assert conn.execute(text("PRAGMA foreign_key_check")).all() == []


def test_upgrade_keeps_unassigned_work_and_its_dependents(migration):
    config, engine = migration
    command.upgrade(config, "f7ac23d4e581")
    with engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO participants (id, event_id, type, display_name, status, created_at)
            VALUES ('p', 'event', 'human', 'One', 'active', CURRENT_TIMESTAMP)
        """)
        )
        # SQLite allows two rows with identical version and NULL project.
        conn.execute(
            text("""
            INSERT INTO submissions (id, event_id, participant_id, version, status, created_at)
            VALUES ('one', 'event', 'p', 1, 'final', CURRENT_TIMESTAMP),
                   ('two', 'event', 'p', 1, 'draft', CURRENT_TIMESTAMP)
        """)
        )
        conn.execute(
            text("""
            INSERT INTO files (id, submission_id, path, mime_type, size_bytes, sha256, created_at)
            VALUES ('f', 'two', 'upload.txt', 'text/plain', 1, 'hash', CURRENT_TIMESTAMP)
        """)
        )
        conn.execute(
            text("""
            INSERT INTO scores (id, submission_id, score_value, status)
            VALUES ('s', 'one', 42, 'scored')
        """)
        )
    command.upgrade(config, "head")
    with engine.begin() as conn:
        columns = {c["name"]: c for c in inspect(conn).get_columns("submissions")}
        assert not columns["project_id"]["nullable"]
        linked = conn.execute(
            text("""
            SELECT s.id, s.version, p.proposed_by_participant_id, p.status
            FROM submissions s JOIN projects p ON p.id = s.project_id ORDER BY s.id
        """)
        ).all()
        assert linked == [("one", 1, "p", "rejected"), ("two", 1, "p", "rejected")]
        assert conn.execute(text("SELECT submission_id FROM files")).scalar_one() == "two"
        assert conn.execute(text("SELECT score_value FROM scores")).scalar_one() == 42
        assert conn.execute(text("PRAGMA foreign_key_check")).all() == []
        with pytest.raises(IntegrityError):
            conn.execute(text("UPDATE submissions SET project_id=NULL WHERE id='one'"))
