"""
Shared pytest fixtures.

Sets up a temporary SQLite database and a minimal env for every test so
tests never need a real .env file or real JWT secrets.
"""

from __future__ import annotations

import os

import pytest
from httpx import ASGITransport, AsyncClient

# ------------------------------------------------------------------ #
# Minimal valid env — set BEFORE app modules are imported by tests
# ------------------------------------------------------------------ #
MINIMAL_ENV = {
    "APP_BASE_URL": "http://localhost:7860",
    "JWT_SECRET": "test-secret-do-not-use-in-production",
    "ADMIN_SEED_EMAILS": "admin@test.local",
    "ADMIN_PASSWORD": "test-admin-pass",
    "EVENT_ID": "test-event",
    "EVENT_TITLE": "Test Event",
    "EVENT_START": "2026-01-01T09:00:00+00:00",
    "EVENT_END": "2026-01-02T17:00:00+00:00",
    "LOG_LEVEL": "WARNING",
    # The suite fires many requests from one client — don't throttle it.
    # Rate limiting is exercised by its own tests, which enable it explicitly.
    "ENABLE_RATE_LIMIT": "false",
    "ENABLE_WORKER": "false",
    "AUTO_TRANSITIONS": "false",
    "DEMO_STAGES": "false",
}


@pytest.fixture(scope="session", autouse=True)
def _set_env(tmp_path_factory):
    """Inject env vars for the whole test session before any import."""
    tmp = tmp_path_factory.mktemp("data")
    db_file = str(tmp / "test.db")
    upload_dir = str(tmp / "uploads")
    os.makedirs(upload_dir, exist_ok=True)

    env = {
        **MINIMAL_ENV,
        "DB_PATH": db_file,
        "UPLOAD_DIR": upload_dir,
        "PRIVATE_UPLOAD_DIR": str(tmp / "private"),
        "BACKUP_DIR": str(tmp / "backups"),
    }
    with pytest.MonkeyPatch.context() as patch:
        for key, value in env.items():
            patch.setenv(key, value)
        for key in (
            "GITHUB_TOKEN",
            "HACKRITUAL_GITHUB_TOKEN",
            "GITHUB_EXPORT_REPO",
            "ACCESS_KEY_SECRET",
        ):
            patch.delenv(key, raising=False)
        yield db_file


@pytest.fixture(scope="session", autouse=True)
def _create_tables(_set_env):
    """Create all DB tables once per test session (after env is set)."""
    import app.models  # noqa: F401 — registers all models on Base.metadata
    from app.database import Base, SessionLocal, engine
    from app.services.event import ensure_event

    Base.metadata.create_all(engine)
    # ASGITransport does not invoke lifespan. Seed the event even for a
    # focused test run, as startup does before serving the first request.
    with SessionLocal() as db:
        ensure_event(db)
        db.commit()
    yield
    engine.dispose()


@pytest.fixture()
async def client(_create_tables):
    """Async HTTP client wired to an in-process app without background workers."""
    from app.main import create_app
    app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac
