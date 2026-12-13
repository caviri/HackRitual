"""Recovery rehearsal using only isolated synthetic data and a copied archive."""

import asyncio
import hashlib
import io
import json
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.orm import Session


@asynccontextmanager
async def _site(root, monkeypatch, *, fresh=False):
    from app.config import settings
    from app.database import Base, _make_engine, get_db
    from app.main import create_app
    from app.models.event import Event
    from app.services.seeder import seed_admin_users

    root.mkdir(exist_ok=True)
    with monkeypatch.context() as patch:
        for field, name in [
            ("db_path", "app.db"),
            ("upload_dir", "uploads"),
            ("private_upload_dir", "private"),
            ("backup_dir", "backups"),
        ]:
            patch.setattr(settings, field, str(root / name))
        patch.setattr(settings, "backup_retention", 2)
        patch.setattr(settings, "access_key_secret", "test-restore-key-material-for-this-test-only")
        engine = _make_engine(settings.db_path)

        def temp_db():
            with Session(engine) as db:
                yield db

        try:
            if fresh:
                Base.metadata.create_all(engine)
                with Session(engine) as db:
                    db.add(
                        Event(
                            id=settings.event_id,
                            title="Rehearsal",
                            state="DRAFT",
                            start_at=settings.event_start,
                            end_at=settings.event_end,
                        )
                    )
                    seed_admin_users(db)
                    db.commit()
            app = create_app()
            app.dependency_overrides[get_db] = temp_db
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                yield client, engine
        finally:
            engine.dispose()


@pytest.fixture
async def site(tmp_path, monkeypatch):
    async with _site(tmp_path / "source", monkeypatch, fresh=True) as active:
        yield active


async def _sign_in(client, key=None):
    from app.config import settings

    response = await client.post(
        "/api/auth/login", json={"password": key or settings.admin_password}
    )
    assert response.status_code == 200, response.text
    return response.json()["user"]["id"]


async def test_admin_snapshots_during_registration_and_rotation(site, monkeypatch):
    from app.config import settings
    from app.database import active_demo_stage
    from app.services.backups import run_due_backup

    client, _ = site
    path = "/api/admin/backups"
    assert (await client.get(path)).status_code == 401
    assert (await client.post(path)).status_code == 401
    await _sign_in(client)
    token = active_demo_stage.set("DRAFT")
    try:
        assert (await client.post(path)).status_code == 409
    finally:
        active_demo_stage.reset(token)
    assert (await client.get(path)).json()["age_seconds"] is None
    root = Path(settings.backup_dir)
    root.mkdir(exist_ok=True)
    other = root / "keep-me.zip"
    other.write_bytes(b"unrelated")
    monkeypatch.setattr(settings, "backup_interval_minutes", 0)
    assert run_due_backup() is None
    monkeypatch.setattr(settings, "backup_interval_minutes", 5)
    scheduled = run_due_backup()
    assert scheduled and run_due_backup() is None
    for _ in range(2):
        created = await client.post(path)
        assert created.status_code == 201, created.text
    report = (await client.get(path)).json()
    assert len(report["backups"]) == 2 and 0 <= report["age_seconds"] < 60
    assert report["backups"][0]["name"] == created.json()["name"]
    assert not (root / scheduled["name"]).exists()
    assert other.read_bytes() == b"unrelated"
    assert (await client.get(path + "/keep-me.zip/download")).status_code == 404
    monkeypatch.setattr(settings, "storage_reserve_bytes", 1 << 60)
    assert (await client.post(path)).status_code == 507
    assert {p.name for p in root.iterdir()} == {e["name"] for e in report["backups"]} | {other.name}


async def test_concurrent_requests_never_publish_an_unfinished_snapshot(site, monkeypatch):
    import threading

    from app.services import backups

    client, _ = site
    await _sign_in(client)
    started = threading.Event()
    release = threading.Event()
    snapshot = backups._snapshot

    def blocked(work):
        started.set()
        assert release.wait(10)
        return snapshot(work)

    monkeypatch.setattr(backups, "_snapshot", blocked)
    task = asyncio.create_task(asyncio.to_thread(backups.create_backup))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        assert (await client.post("/api/admin/backups")).status_code == 409
        assert (await client.get("/api/admin/backups")).json()["backups"] == []
    finally:
        release.set()
        completed = await task
    [entry] = (await client.get("/api/admin/backups")).json()["backups"]
    assert entry["name"] == completed["name"]


async def test_off_volume_restore_reopens_sign_in_files_and_scores(site, tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from app.cli import app
    from app.config import settings
    from app.models.event import Event
    from app.models.file import File
    from app.models.participant import Participant
    from app.models.project import Project
    from app.models.score import Score
    from app.models.submission import Submission
    from app.models.user import User
    from app.services.wasm_store import save_wasm, set_active_scorer
    from tests.test_storage import _png
    from tests.test_submission_files import _file

    client, engine = site
    await _sign_in(client)
    csv = b"name,email\nAda,ada@restore.test\n"
    imported = await client.post(
        "/api/admin/users/import-csv", files=_file("a.csv", csv, "text/csv")
    )
    account = imported.json()["created"][0]
    with Session(engine) as db:
        db.get(Event, settings.event_id).state = "OPEN"
        participant = Participant(event_id=settings.event_id, type="human", display_name="Ada")
        db.add(participant)
        db.flush()
        project = Project(
            event_id=settings.event_id,
            proposed_by_participant_id=participant.id,
            title="Replay",
            description="d",
            status="approved",
        )
        db.add(project)
        db.flush()
        sub = Submission(
            event_id=settings.event_id,
            project_id=project.id,
            participant_id=participant.id,
            version=1,
            title="Replay",
            status="draft",
        )
        db.add(sub)
        db.commit()
        sub_id = sub.id
    url = f"/api/submissions/{sub_id}"
    attached = await client.post(
        url + "/files", files=_file("notes.txt", b"evidence", "text/plain")
    )
    assert attached.status_code == 201, attached.text
    fid = attached.json()["id"]
    portrait = await client.post("/api/me/portrait", files=_file("face.png", _png(), "image/png"))
    assert (await client.patch("/api/me/publication", json={"publish_portrait": True})).is_success
    public = portrait.json()["portrait"]["url"]
    image = (await client.get(public)).content
    module = b"\x00asm\x01\x00\x00\x00"
    sha, _ = save_wasm(module)
    with Session(engine) as db:
        original = db.get(User, portrait.json()["id"]).portrait_original_path
        private = db.get(File, fid).path
        db.get(Submission, sub_id).status = "final"
        db.add(
            Score(
                submission_id=sub_id, status="scored", score_value=42, scorer_version="default-1.0"
            )
        )
        set_active_scorer(
            db, {"type": "wasm", "version": f"wasm:sha256:{sha}", "path": f"{sha}.wasm"}
        )
    assert (await client.get(url + "/score")).json()["score_value"] == 42
    from app.services.export import build_export

    with Session(engine) as db, zipfile.ZipFile(io.BytesIO(build_export(db))) as archive:
        assert archive.read(f"private/{private}") == b"evidence"
        assert archive.read(f"private/{original}") == _png()
        assert archive.read(f"scoring/{sha}.wasm") == module
        assert archive.read(public.removeprefix("/")) == image
    backup = await client.post("/api/admin/backups")
    assert backup.status_code == 201, backup.text
    download = backup.json()["download_url"]
    response = await client.get(download)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert {
            "db/app.db",
            "manifest.json",
            f"scoring/{sha}.wasm",
            f"private/{private}",
            f"private/{original}",
            public.removeprefix("/"),
        } <= names
        assert all("secret" not in name and ".env" not in name for name in names)
    copy = tmp_path / "off-volume.zip"
    copy.write_bytes(response.content)
    assert await _sign_in(client, account["access_password"]) == account["user_id"]
    for request in (
        client.get("/api/admin/backups"),
        client.post("/api/admin/backups"),
        client.get(download),
    ):
        assert (await request).status_code == 403

    target = tmp_path / "recovered"
    result = CliRunner().invoke(app, ["restore", str(copy), str(target)])
    assert result.exit_code == 0, (result.output, result.exception)
    assert (target / "private" / original).read_bytes() == _png()
    assert (
        hashlib.sha256((target / "private" / private).read_bytes()).hexdigest()
        == attached.json()["sha256"]
    )
    async with _site(target, monkeypatch) as (restored, _):
        assert await _sign_in(restored, account["access_password"]) == account["user_id"]
        await _sign_in(restored)
        assert (await restored.get(url + "/score")).json()["score_value"] == 42
        assert (await restored.get(f"{url}/files/{fid}")).content == b"evidence"
        assert (await restored.get(f"/uploads/{private}")).status_code == 404
        assert (await restored.get(public)).content == image
        assert (await restored.get("/api/scoring/preview-module")).content == module


async def test_failure_preserves_last_good_archive_and_rejects_corrupt_restore(site, tmp_path):
    from app.config import settings
    from app.services.backups import create_backup
    from app.services.recovery import BackupError, restore_backup
    from app.services.wasm_store import set_active_scorer

    _, engine = site
    root = Path(settings.backup_dir)
    good = root / create_backup()["name"]
    with Session(engine) as db:
        set_active_scorer(db, {"type": "wasm", "path": "missing.wasm"})
    with pytest.raises(BackupError):
        create_backup()
    assert list(root.iterdir()) == [good]
    target = tmp_path / "recovered"
    target.mkdir()
    existing = target / "mine"
    existing.write_text("preserve me")
    with pytest.raises(BackupError):
        restore_backup(good, target)
    assert existing.read_text() == "preserve me"
    broken = tmp_path / "bad.zip"
    for bad_member in ("../outside", "db/app.db", "private/..\\outside"):
        with zipfile.ZipFile(good) as original, zipfile.ZipFile(broken, "w") as altered:
            for item in original.namelist():
                if item != bad_member:
                    altered.writestr(item, original.read(item))
            altered.writestr(bad_member, b"invalid")
        with pytest.raises(BackupError):
            restore_backup(broken, tmp_path / "bad-restore")
        assert not (tmp_path / "outside").exists()
        assert not (tmp_path / "bad-restore").exists()
    with zipfile.ZipFile(good) as archive:
        assert json.loads(archive.read("manifest.json"))["event_id"] == settings.event_id


async def test_restored_wasm_executes_the_same_verdict(site, tmp_path, monkeypatch):
    pytest.importorskip("wasmtime")

    from app.config import settings
    from app.scoring.wasm_scorer import WasmScorer
    from app.services.backups import create_backup
    from app.services.recovery import restore_backup
    from tests.test_wasm_scoring import _wasm_upload

    client, _ = site
    await _sign_in(client)
    upload = await client.post("/api/admin/scoring/upload-wasm", files=_wasm_upload())
    assert upload.status_code == 200, upload.text
    expected = upload.json()
    source = Path(settings.backup_dir) / create_backup()["name"]
    target = tmp_path / "wasm-recovery"
    restore_backup(source, target)
    async with _site(target, monkeypatch) as (restored, _):
        await _sign_in(restored)
        info = (await restored.get("/api/admin/scoring/info")).json()
        assert info["scorer_version"] == expected["scorer_version"]
        module = (await restored.get("/api/scoring/preview-module")).content
        result = WasmScorer(module, version=info["scorer_version"]).score({"title": "test"}, [])
        assert result.score_value == expected["test_result"]["score"] == 42


async def test_scheduled_worker_takes_an_initial_snapshot_and_stops(site):
    from app.services.backups import backup_loop, backup_status

    stop = asyncio.Event()
    task = asyncio.create_task(backup_loop(stop))
    try:
        async with asyncio.timeout(5):
            while not backup_status()["backups"]:
                await asyncio.sleep(0.01)
    finally:
        stop.set()
        await asyncio.wait_for(task, timeout=2)
    assert len(backup_status()["backups"]) == 1


async def test_failed_writer_leaves_no_partial_snapshot(site, monkeypatch):
    from app.config import settings
    from app.services import backups
    from app.services.recovery import BackupError

    root = Path(settings.backup_dir)
    first = root / backups.create_backup()["name"]

    def interrupted(*args):
        raise OSError("simulated I/O failure")

    monkeypatch.setattr(backups, "write_member", interrupted)
    with pytest.raises(BackupError):
        backups.create_backup()
    assert list(root.iterdir()) == [first]


async def test_legacy_export_and_scheduled_snapshots_skip_source_secrets(site):
    from app.config import settings
    from app.services.backups import create_backup
    from app.services.export import build_export

    _, engine = site
    Path(settings.db_path + ".access-secret").write_text("synthetic key material")
    (Path(settings.upload_dir) / ".env").write_text("synthetic configuration")
    with Session(engine) as db:
        with zipfile.ZipFile(io.BytesIO(build_export(db))) as archive:
            assert "uploads/.env" not in archive.namelist()
    path = Path(settings.backup_dir) / create_backup()["name"]
    with zipfile.ZipFile(path) as archive:
        assert set(archive.namelist()) == {"db/app.db", "manifest.json"}
