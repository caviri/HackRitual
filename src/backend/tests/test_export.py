"""
Tests for the structured JSON export bundle (Step 11).

Covers bundle contents and manifest, email redaction (public vs private),
absence of secrets, determinism, and the admin preview/generate/download
endpoints.
"""

import io
import json
import uuid
import zipfile
from datetime import UTC, datetime

import pytest
from fastapi import status


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _set_event(state: str = "FINAL", config: dict | None = None) -> None:
    from app.config import settings
    from app.database import SessionLocal
    from app.models.event import Event

    with SessionLocal() as db:
        event = db.get(Event, settings.event_id)
        if event is None:
            event = Event(
                id=settings.event_id,
                title="Test Event",
                type="hackathon",
                start_at=datetime(2026, 1, 1, tzinfo=UTC),
                end_at=datetime(2026, 1, 2, tzinfo=UTC),
            )
            db.add(event)
        event.state = state
        event.config_json = json.dumps(config) if config else None
        db.commit()


def _make_participant(role: str = "user") -> tuple[str, str, str]:
    """Create user + solo participant. Returns (token, participant_id, email)."""
    from app.config import settings
    from app.database import SessionLocal
    from app.models.participant import Participant
    from app.models.participant_member import ParticipantMember
    from app.models.user import User
    from app.services.auth import create_jwt

    email = f"exp_{uuid.uuid4()}@test.local"
    with SessionLocal() as db:
        user = User(email=email, role=role)
        db.add(user)
        db.flush()
        participant = Participant(
            event_id=settings.event_id,
            type="human",
            display_name=f"P-{user.id[:6]}",
            status="active",
        )
        db.add(participant)
        db.flush()
        db.add(
            ParticipantMember(
                participant_id=participant.id, user_id=user.id, role_in_team="captain"
            )
        )
        db.commit()
        return create_jwt(user), participant.id, email


# ============================================================================ #
# Bundle service
# ============================================================================ #
class TestExportBundle:
    def test_bundle_contains_required_files(self):
        from app.database import SessionLocal
        from app.services.export_bundle import RedactionConfig, build_bundle

        _set_event("FINAL")
        _make_participant()
        with SessionLocal() as db:
            payload = build_bundle(db, RedactionConfig(mode="public"))

        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            names = set(zf.namelist())
            manifest = json.loads(zf.read("manifest.json"))

        required = {
            "manifest.json",
            "participants.json",
            "teams.json",
            "agents.json",
            "submissions.json",
            "scores.json",
            "statistics.json",
            "audit_log.json",
        }
        assert required <= names
        assert manifest["schema_version"] == "1.0.0"
        assert manifest["event"]["state"] == "FINAL"
        assert manifest["counts"]["participants"] >= 1

    def test_public_mode_omits_email_identifiers(self):
        from app.database import SessionLocal
        from app.services.export_bundle import (
            RedactionConfig,
            build_bundle,
        )

        _set_event("FINAL")
        _token, pid, email = _make_participant()

        with SessionLocal() as db:
            public = build_bundle(db, RedactionConfig(mode="public"))
            private = build_bundle(db, RedactionConfig(mode="private"))

        def _participant(payload, pid):
            with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                parts = json.loads(zf.read("participants.json"))
            return next(p for p in parts if p["id"] == pid)

        pub = _participant(public, pid)
        assert "email" not in pub
        assert "email_hash" not in pub

        priv = _participant(private, pid)
        assert priv["email"] == email
        assert "email_hash" not in priv

    def test_no_secrets_in_bundle(self):
        from app.database import SessionLocal
        from app.services.export_bundle import RedactionConfig, build_bundle

        _set_event("FINAL")
        _make_participant()
        with SessionLocal() as db:
            payload = build_bundle(db, RedactionConfig(mode="full"))

        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            blob = b" ".join(zf.read(n) for n in zf.namelist()).decode("utf-8")

        for secret in ("api_key_hash", "JWT_SECRET", "jwt_secret"):
            assert secret not in blob

    def test_deterministic_except_timestamp(self):
        from app.database import SessionLocal
        from app.services.export_bundle import RedactionConfig, build_bundle

        _set_event("FINAL")
        _make_participant()
        with SessionLocal() as db:
            a = build_bundle(db, RedactionConfig(mode="public"))
            b = build_bundle(db, RedactionConfig(mode="public"))

        def _without_manifest(payload):
            with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                return {n: zf.read(n) for n in zf.namelist() if n != "manifest.json"}

        # Every section but the timestamped manifest is byte-identical.
        assert _without_manifest(a) == _without_manifest(b)


# ============================================================================ #
# Endpoints
# ============================================================================ #
class TestExportEndpoints:
    @pytest.mark.asyncio
    async def test_download_names_keep_unusual_event_ids_out_of_file_paths(
        self, client, monkeypatch
    ):
        from app.config import settings
        from app.database import SessionLocal
        from app.models.event import Event

        token, _, _ = _make_participant(role="admin")
        monkeypatch.setattr(settings, "event_id", 'winter/2026 "final"')
        _set_event("FINAL")
        try:
            for suffix in ("/showcase.json", "/showcase.html?dl=1", ".zip"):
                result = await client.get(f"/api/export{suffix}", headers=_headers(token))
                assert result.status_code == 200
                filename = result.headers["content-disposition"].split("filename=")[1].strip('"')
                assert filename.startswith("hackritual-winter-2026-final")
                assert "/" not in filename and '"' not in filename
            assert result.content.startswith(b"PK")
        finally:
            with SessionLocal() as db:
                db.delete(db.get(Event, settings.event_id))
                db.commit()

    @pytest.mark.asyncio
    async def test_showcase_can_be_opened_or_saved_offline_with_literal_text(self, client):
        from app.config import settings
        from app.database import SessionLocal
        from app.models.event import Event

        _set_event("OPEN")
        title = "Brace </script> & <example>"
        with SessionLocal() as db:
            event = db.get(Event, settings.event_id)
            previous = event.title
            event.title = title
            db.commit()
            try:
                preview = await client.get("/api/export/showcase.html")
                saved = await client.get("/api/export/showcase.html?dl=1")
            finally:
                event.title = previous
                db.commit()
        assert preview.headers["content-disposition"].startswith("inline;")
        assert saved.headers["content-disposition"].startswith("attachment;")
        for response in (preview, saved):
            assert response.status_code == 200
            assert "no-store" in response.headers["cache-control"]
            assert "fonts.googleapis.com" not in response.text
            assert "fonts.gstatic.com" not in response.text
            assert response.text.count("</script>") == 1
            embedded = response.text.split('id="hackritual-showcase">')[1].split("</script>")[0]
            assert json.loads(embedded)["event"]["title"] == title

    @pytest.mark.asyncio
    @pytest.mark.parametrize("mode", ["public", "private"])
    @pytest.mark.parametrize("audit", [False, True])
    async def test_preview_matches_archive_audience_and_audit_choice(self, client, mode, audit):
        _set_event("OPEN")
        token, _, email = _make_participant(role="admin")
        options = {"redaction_mode": mode, "include_audit": audit}
        headers = _headers(token)
        preview = await client.get("/api/admin/export/preview", params=options, headers=headers)
        assert preview.status_code == 200
        assert "no-store" in preview.headers["cache-control"]
        generated = await client.post("/api/admin/export", json=options, headers=headers)
        receipt = generated.json()
        download = await client.get(receipt["download_url"], headers=headers)
        assert download.status_code == 200
        assert receipt["size_bytes"] == len(download.content)
        assert mode in download.headers["content-disposition"]
        assert "no-store" in download.headers["cache-control"]
        with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
            contents = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(contents["manifest.json"])
        assert manifest["privacy"]["redaction_mode"] == mode
        assert manifest["counts"] == preview.json()["counts"]
        assert ("audit_log.json" in contents) is audit
        assert ("audit_log" in manifest["counts"]) is audit
        assert (email.encode() in b"".join(contents.values())) is (mode == "private")
        assert ("index.html" in contents) is (mode == "public")
        if mode == "public":
            assert b"<!doctype html>" in contents["index.html"]
            assert b"fonts.googleapis.com" not in contents["index.html"]
        size = sum(len(data) for data in contents.values())
        assert abs(preview.json()["estimated_size_mb"] * 1024 * 1024 - size) < 100

    @pytest.mark.asyncio
    async def test_download_stays_bound_to_the_generating_event(self, client, monkeypatch):
        from app.config import settings

        _set_event("OPEN")
        token, _, _ = _make_participant(role="admin")
        headers = _headers(token)
        archive = await client.post(
            "/api/admin/export", json={"redaction_mode": "private"}, headers=headers
        )
        url = archive.json()["download_url"]
        assert (await client.get(url)).status_code == 401
        monkeypatch.setattr(settings, "event_id", "different-event")
        assert (await client.get(url, headers=headers)).status_code == 404

    @pytest.mark.asyncio
    async def test_export_honors_storage_reserve(self, client, monkeypatch):
        from app.config import settings

        _set_event("OPEN")
        token, _, _ = _make_participant(role="admin")
        monkeypatch.setattr(settings, "storage_reserve_bytes", 2**62)
        generated = await client.post("/api/admin/export", json={}, headers=_headers(token))
        assert generated.status_code == 507
        assert "download_url" not in generated.text

    @pytest.mark.asyncio
    async def test_preview_requires_admin(self, client):
        _set_event("FINAL")
        token, _, _ = _make_participant()
        resp = await client.get("/api/admin/export/preview", headers=_headers(token))
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.asyncio
    async def test_generate_and_download(self, client):
        _set_event("FINAL")
        admin_token, _, _ = _make_participant(role="admin")

        preview = await client.get(
            "/api/admin/export/preview", headers=_headers(admin_token)
        )
        assert preview.status_code == 200
        assert "participants" in preview.json()["counts"]

        gen = await client.post(
            "/api/admin/export",
            json={"redaction_mode": "public"},
            headers=_headers(admin_token),
        )
        assert gen.status_code == 200
        export_id = gen.json()["export_id"]
        assert gen.json()["size_bytes"] > 0

        dl = await client.get(
            f"/api/admin/export/{export_id}/download", headers=_headers(admin_token)
        )
        assert dl.status_code == 200
        assert dl.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
            assert "manifest.json" in zf.namelist()

    @pytest.mark.asyncio
    async def test_download_unknown_404(self, client):
        _set_event("FINAL")
        admin_token, _, _ = _make_participant(role="admin")
        resp = await client.get(
            f"/api/admin/export/{uuid.uuid4()}/download", headers=_headers(admin_token)
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.asyncio
    async def test_export_works_in_any_state(self, client):
        # Snapshot semantics — export is allowed even mid-event (OPEN).
        _set_event("OPEN")
        admin_token, _, _ = _make_participant(role="admin")
        gen = await client.post(
            "/api/admin/export",
            json={"redaction_mode": "public"},
            headers=_headers(admin_token),
        )
        assert gen.status_code == 200
