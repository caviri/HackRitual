"""Upgrades, login and recovery for organizer-issued credentials."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from tests.test_event import _headers, _make_user, _reset_event


def _legacy_database(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    path = tmp_path / "event.db"
    monkeypatch.setenv("DB_PATH", str(path))
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "alembic"))
    command.upgrade(config, "d0e1f2a3b4c5")
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany(
            """INSERT INTO users (id, email, role, status, created_at, access_password)
               VALUES (?, ?, 'user', ?, CURRENT_TIMESTAMP, ?)""",
            [
                ("old", "old@test.local", "active", "old-marsh-4927"),
                ("disabled", "off@test.local", "inactive", "old-ember-4928"),
                ("empty", "empty@test.local", "active", None),
            ],
        )
    return path, config


@pytest.mark.parametrize("secret", [None, "a" * 64])
async def test_existing_user_can_sign_in_after_upgrade(tmp_path, monkeypatch, secret):
    from alembic import command
    from app.config import settings
    from app.database import get_db
    from app.main import create_app

    path, config = _legacy_database(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "access_key_secret", secret)
    command.upgrade(config, "head")
    assert b"old-marsh-4927" not in path.read_bytes()
    assert b"old-ember-4928" not in path.read_bytes()
    with closing(sqlite3.connect(path)) as db:
        columns = {col[1] for col in db.execute("PRAGMA table_info(users)")}
        assert "access_password" not in columns
        verifiers = dict(db.execute("SELECT id, access_key_verifier FROM users"))
        assert verifiers["empty"] is None
        assert verifiers["old"] and verifiers["disabled"]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

    # A migration may run in a separate process from the server. If no
    # secret was supplied, verify we can move the generated one to the env.
    fallback = Path(f"{path}.access-secret")
    if secret is None:
        assert fallback.is_file()
        if os.name != "nt":
            assert fallback.stat().st_mode & 0o077 == 0
        secret = fallback.read_text().strip()
        assert len(secret) >= 32
        monkeypatch.setattr(settings, "access_key_secret", secret)
    else:
        assert not fallback.exists()
    assert secret.encode() not in path.read_bytes()
    monkeypatch.setattr(settings, "db_path", str(path))
    monkeypatch.setattr(settings, "jwt_secret", "changed-session-signing-key-" * 2)

    engine = create_engine(f"sqlite:///{path}")

    def session():
        with Session(engine) as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            login = await ac.post("/api/auth/login", json={"password": "  OLD-Marsh-4927 "})
            assert login.status_code == 200, login.text
            assert login.json()["user"]["id"] == "old"
            for invalid in ("old-ember-4928", verifiers["old"]):
                login = await ac.post("/api/auth/login", json={"password": invalid})
                assert login.status_code == 401
    finally:
        engine.dispose()


def test_upgrade_rejects_ambiguous_old_credentials_before_changing_schema(tmp_path, monkeypatch):
    from alembic import command

    path, config = _legacy_database(tmp_path, monkeypatch)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE users SET access_password = 'OLD-MARSH-4927' WHERE id='empty'")
    with pytest.raises(RuntimeError, match="duplicate"):
        command.upgrade(config, "head")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT access_password FROM users WHERE id='old'").fetchone() == (
            "old-marsh-4927",
        )
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("d0e1f2a3b4c5",)


def test_verifier_uses_a_dedicated_secret(monkeypatch):
    from app.config import settings
    from app.services.passwords import access_key_verifier

    monkeypatch.setattr(settings, "access_key_secret", "a" * 64)
    first = access_key_verifier("amber-lark-1234")
    assert first == access_key_verifier("  AMBER-lark-1234 ")
    monkeypatch.setattr(settings, "access_key_secret", "b" * 64)
    assert first != access_key_verifier("amber-lark-1234")


def test_invalid_access_key_secret_is_never_used(tmp_path, monkeypatch):
    from pydantic import ValidationError

    from app.config import Settings, settings
    from app.services.passwords import access_key_verifier

    for invalid in ("too short", " " * 64, settings.jwt_secret):
        with pytest.raises(ValidationError, match="ACCESS_KEY_SECRET"):
            Settings(access_key_secret=invalid)
    monkeypatch.setattr(settings, "access_key_secret", None)
    monkeypatch.setattr(settings, "db_path", str(tmp_path / "invalid.db"))
    path = tmp_path / "invalid.db.access-secret"
    path.write_text("incomplete")
    with pytest.raises(RuntimeError, match="ACCESS_KEY_SECRET"):
        access_key_verifier("fern-branch-1249")
    assert path.read_text() == "incomplete"


def test_first_keeper_can_recover_without_rotating_other_keys(monkeypatch):
    from app.config import settings
    from app.database import Base
    from app.models.user import User
    from app.services.auth import get_user_by_password
    from app.services.passwords import access_key_verifier
    from app.services.seeder import seed_admin_users

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "admin_seed_emails", "one@test.local,two@test.local")
    monkeypatch.setattr(settings, "admin_password", "First-Keeper-7041")
    with Session(engine) as db:
        seed_admin_users(db)
        db.commit()
        primary = get_user_by_password(db, "First-Keeper-7041")
        assert primary.email == "one@test.local"
        assert primary.access_key_verifier == access_key_verifier("first-keeper-7041")
        secondary = db.query(User).filter_by(email="two@test.local").one()
        previous = secondary.access_key_verifier
        assert previous
        primary.role = "user"
        primary.status = "inactive"
        db.commit()

        monkeypatch.setattr(settings, "admin_password", "Reset-Keeper-9882")
        seed_admin_users(db)
        db.commit()
        assert get_user_by_password(db, "first-keeper-7041") is None
        recovered = get_user_by_password(db, "reset-keeper-9882")
        assert recovered.id == primary.id and recovered.role == "admin"
        assert secondary.access_key_verifier == previous


async def test_approval_and_reissue_report_current_waiting_status(tmp_path):
    from tests.event_site import isolated_event

    async with isolated_event(tmp_path) as site:
        await site.configure(event_capacity=1)
        await site.admit("First person")
        pending = await site.petition("Next person")
        approval = await site.client.post(
            f"/api/admin/applications/{pending}/approve", headers=site.admin
        )
        person = approval.json()["user"]
        assert person["is_waiting"] is True
        path = f"/api/admin/users/{person['id']}/regenerate-password"
        assert (await site.client.post(path, headers=site.admin)).json()["is_waiting"] is True
        await site.configure(event_capacity=2)
        assert (await site.client.post(path, headers=site.admin)).json()["is_waiting"] is False


@pytest.mark.parametrize("state", ["DRAFT", "OPEN", "FROZEN", "FINAL", "ARCHIVED"])
async def test_keeper_issuance_obeys_the_event_gate(client, state):
    from app.database import SessionLocal
    from app.models.application import Application
    from app.models.audit_log import AuditLog
    from app.models.user import User

    _reset_event("OPEN")
    headers = _headers(_make_user("admin"))
    email = f"{uuid4()}@example.test"
    walk_in = f"{uuid4()}@example.test"
    application = await client.post("/api/applications", json={"email": email, "name": "Mira"})
    assert application.status_code == 201
    _reset_event(state, '{"registration_open":false}')
    try:
        decision = await client.post(
            f"/api/admin/applications/{application.json()['id']}/approve", headers=headers
        )
        batch = await client.post(
            "/api/admin/users/import-csv",
            headers=headers,
            files={"file": ("entry.csv", f"name,email\nRae,{walk_in}\n", "text/csv")},
        )
        with SessionLocal() as db:
            users = db.query(User).filter(User.email.in_([email, walk_in])).all()
            if state in ("DRAFT", "OPEN"):
                assert decision.status_code == batch.status_code == 200
                assert len(users) == 2
                entry = (
                    db.query(AuditLog)
                    .filter_by(action="users.csv_imported")
                    .order_by(AuditLog.created_at.desc())
                    .first()
                )
                assert entry.actor_user_id
                assert json.loads(entry.metadata_json)["registration_override"] is True
                password = batch.json()["created"][0]["access_password"]
                for row in db.query(AuditLog):
                    assert password not in (row.metadata_json or "")
            else:
                assert decision.status_code == batch.status_code == 409
                assert not users
                assert db.query(Application).filter_by(email=email).one().status == "pending"
                assert db.query(Application).filter_by(email=walk_in).count() == 0
    finally:
        _reset_event("OPEN")
