"""A single build can host unrelated events without losing local edits."""

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from typer.testing import CliRunner

PRESETS = Path(__file__).parents[1] / "presets"
PAPER = PRESETS / "print-workshop.json"
GARDEN = PRESETS / "garden-lab.json"


@pytest.fixture()
def sessions(tmp_path, monkeypatch):
    from app import database
    from app.config import settings

    monkeypatch.setattr(settings, "db_path", str(tmp_path / "preset.db"))
    engine = create_engine(f"sqlite:///{settings.db_path}")
    database.Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr(database, "SessionLocal", factory)
    try:
        yield factory
    finally:
        engine.dispose()


def _run(path, *args, expected=0):
    from app.cli import app

    result = CliRunner().invoke(app, ["preset", str(path), *args])
    assert result.exit_code == expected, (result.output, result.exception)
    return result.output


def test_preview_never_creates_a_database_or_changes_rows(sessions, tmp_path, monkeypatch):
    from app.config import settings
    from app.models.audit_log import AuditLog
    from app.models.event import Event
    from app.models.page import Page

    original = Path(settings.db_path).read_bytes()
    assert "dry run" in _run(PAPER, "--dry-run").lower()
    assert Path(settings.db_path).read_bytes() == original
    with sessions() as db:
        for model in (Event, Page, AuditLog):
            assert db.query(model).count() == 0
    _run(PAPER)
    with sessions() as db:
        config = db.query(Event).one().config_json
    assert "title" in _run(GARDEN, "--dry-run")
    with sessions() as db:
        assert db.query(Event).one().config_json == config
        assert db.query(AuditLog).count() == 1
    missing = tmp_path / "missing.db"
    monkeypatch.setattr(settings, "db_path", str(missing))
    _run(PAPER, "--dry-run")
    assert not missing.exists()
    missing.touch()
    _run(PAPER, "--dry-run")
    assert missing.read_bytes() == b""


def test_malformed_local_configuration_is_never_overwritten(sessions):
    from app.models.event import Event

    _run(PAPER)
    for damaged in ("{", "[]", '{"public_preset": null}', '{"_preset_fingerprints": []}'):
        with sessions() as db:
            db.query(Event).one().config_json = damaged
            db.commit()
        assert "configuration" in _run(GARDEN, expected=1)
        with sessions() as db:
            assert db.query(Event).one().config_json == damaged


async def test_two_presets_change_only_the_public_settings_and_requested_features(sessions, client):
    from app.models.audit_log import AuditLog
    from app.models.user import User

    for index, path in enumerate((PAPER, GARDEN), 1):
        data = json.loads(path.read_text(encoding="utf8"))
        _run(path)
        _run(path)
        event = (await client.get("/api/event")).json()
        assert event["title"] == data["title"]
        assert "_preset_fingerprints" not in event["config"]
        for key, choice in data["features"].items():
            assert event["config"][key] == choice
        response = await client.get("/api/event/preset")
        assert response.status_code == 200
        assert response.json() == data["public"]
        pages = (await client.get("/api/pages")).json()
        assert len(pages) == len(data["pages"])
        assert {p["slug"]: p["content"] for p in pages} == {
            p["slug"]: p["content"] for p in data["pages"]
        }
        with sessions() as db:
            assert db.query(User).count() == 0
            assert db.query(AuditLog).count() == index


def test_first_import_respects_existing_event_and_page_edits(sessions, monkeypatch):
    from app.config import settings
    from app.models.event import Event
    from app.models.page import Page
    from app.services.event import load_config

    with sessions() as db:
        db.add(
            Event(
                id=settings.event_id,
                title="Our original workshop",
                start_at=settings.event_start,
                end_at=settings.event_end,
                config_json='{"registration_open": false, "team_capacity": 7}',
            )
        )
        db.add(Page(event_id=settings.event_id, slug="arrival", title="Directions", content="Here"))
        db.commit()

    with monkeypatch.context() as patch:
        patch.setattr(settings, "event_id", "a-different-deployment")
        assert "EVENT_ID" in _run(GARDEN, expected=1)
    for preset in (GARDEN, PAPER, GARDEN):
        _run(preset)
        with sessions() as db:
            event = db.query(Event).one()
            assert event.title == "Our original workshop"
            assert not load_config(event)["registration_open"]
            assert load_config(event)["team_capacity"] == 7
            assert db.query(Page).filter_by(slug="arrival").one().content == "Here"
            assert db.query(Page).count() == 2


async def test_reapply_preserves_local_changes_and_hidden_or_deleted_pages(sessions, client):
    from app.models.event import Event
    from app.models.page import Page
    from app.services.event import load_config

    _run(PAPER)
    with sessions() as db:
        event = db.query(Event).one()
        event.title = "An organizer's title"
        config = load_config(event)
        config["auto_score"] = not config["auto_score"]
        config["submission_limit_per_participant"] = 37
        event.config_json = json.dumps(config)
        changed, removed = db.query(Page).order_by(Page.order).all()
        changed.content = "A private organizer correction"
        changed.visible = False
        db.delete(removed)
        db.commit()
    output = _run(GARDEN)
    assert "preserved" in output.lower()
    _run(PAPER)
    with sessions() as db:
        event = db.query(Event).one()
        assert event.title == "An organizer's title"
        assert load_config(event)["submission_limit_per_participant"] == 37
        assert load_config(event)["auto_score"] == config["auto_score"]
        remaining = db.query(Page).one()
        assert not remaining.visible
        assert remaining.content == "A private organizer correction"
    assert (await client.get("/api/pages")).json() == []
    assert "private organizer correction" not in (await client.get("/api/event/preset")).text


def test_invalid_presets_never_log_input_or_apply_partially(sessions, tmp_path):
    from app.models.event import Event
    from app.models.page import Page

    fixture = json.loads(PAPER.read_text(encoding="utf8"))
    bad = tmp_path / "invalid.json"
    for data in (
        {"users": [{"name": "Someone"}]},
        {"JWT_SECRET": "sensitive-marker"},
        {"features": {**fixture["features"], "registration_open": "false"}},
        {"public": {**fixture["public"], "token": "sensitive-marker"}},
        {"public": {**fixture["public"], "organizer_email": "not an address"}},
        {"public": {**fixture["public"], "theme": "url(http://example.org)"}},
        {"public": {**fixture["public"], "credential_subject": "one\nBcc: sensitive-marker"}},
        {"public": {**fixture["public"], "credential_intro": "Include {password}"}},
        {"pages": [fixture["pages"][0]] * 2},
        {"pages": [{**fixture["pages"][0], "slug": "../hidden"}]},
    ):
        bad.write_text(json.dumps({**fixture, **data}), encoding="utf8")
        assert "sensitive-marker" not in _run(bad, expected=1)
    with sessions() as db:
        assert db.query(Event).count() == 0
        assert db.query(Page).count() == 0


def test_no_preset_writes_during_live_events_or_demo_stages(sessions, monkeypatch):
    from app.config import settings
    from app.database import active_demo_stage
    from app.models.event import Event

    _run(PAPER)
    token = active_demo_stage.set("DRAFT")
    try:
        assert "demo" in _run(GARDEN, expected=1).lower()
    finally:
        active_demo_stage.reset(token)
    with monkeypatch.context() as patch:
        patch.setattr(settings, "demo_stages", True)
        assert "demo" in _run(GARDEN, expected=1).lower()
    with sessions() as db:
        event = db.query(Event).one()
        event.state = "OPEN"
        db.commit()
    assert "DRAFT" in _run(GARDEN, expected=1)
    with sessions() as db:
        assert db.query(Event).one().title == json.loads(PAPER.read_text(encoding="utf8"))["title"]
