"""Upload limits, public derivatives, private blobs and interrupted writes."""

import io
from pathlib import Path

import pytest
from PIL import Image

from tests.test_submission_files import (
    _file,
    _headers,
    _make_participant,
    _make_submission,
    _set_event,
)


def _png(colour="green"):
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), colour).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def owner():
    _set_event()
    token, pid = _make_participant()
    return _headers(token), pid, _make_submission(pid)


async def test_attachments_never_use_the_static_mount(client, owner):
    from app.config import settings
    from app.database import SessionLocal
    from app.models.file import File

    headers, pid, sub = owner
    url = f"/api/submissions/{sub}/files"
    upload = await client.post(
        url, headers=headers, files=_file("private.png", _png(), "image/png")
    )
    assert upload.status_code == 201, upload.text
    assert upload.json()["is_public"] is False
    file_id = upload.json()["id"]
    with SessionLocal() as db:
        path = db.get(File, file_id).path
    assert not (Path(settings.upload_dir) / path).exists()
    assert (Path(settings.private_upload_dir) / path).read_bytes() == _png()
    assert (await client.get(f"/uploads/{path}")).status_code == 404
    assert (await client.get(url)).status_code == 401
    assert (await client.get(f"{url}/{file_id}")).status_code == 401
    intruder, _ = _make_participant()
    assert (await client.get(url, headers=_headers(intruder))).status_code == 403
    private = await client.get(f"{url}/{file_id}", headers=headers)
    assert private.content == _png()
    assert "no-store" in private.headers["cache-control"]

    plate = await client.post(
        "/api/uploads",
        files=_file("plate.png", _png(), "image/png"),
        data={"participant_id": pid, "submission_id": sub},
        headers=headers,
    )
    assert plate.status_code == 201, plate.text
    files = (await client.get(url, headers=headers)).json()
    assert {row["id"]: row["is_public"] for row in files} == {
        file_id: False,
        plate.json()["id"]: True,
    }
    public = await client.get(plate.json()["url"])
    assert public.status_code == 200 and public.headers["content-type"] == "image/png"
    assert (
        await client.get(f"{url}/{plate.json()['id']}", headers=headers)
    ).content == public.content
    assert (await client.delete(f"{url}/{plate.json()['id']}", headers=headers)).status_code == 204
    assert (await client.get(plate.json()["url"])).status_code == 404


@pytest.mark.parametrize("depth", [0, 64])
async def test_deep_evidence_paths_survive_download_and_recovery(tmp_path, monkeypatch, depth):
    import uuid
    import zipfile

    from sqlalchemy.orm import Session

    from app.config import settings
    from app.models.event import Event
    from app.models.file import File
    from app.models.participant import Participant
    from app.models.project import Project
    from app.models.submission import Submission
    from app.services.recovery import restore_backup
    from tests.test_backups import _sign_in, _site

    # Even an ordinary file name can exceed Windows MAX_PATH after the
    # event, participant and version directories plus the UUID are added.
    event_id = uuid.uuid4().hex
    monkeypatch.setattr(settings, "event_id", event_id)
    root = tmp_path / ("e" * max(1, 99 - len(str(tmp_path))))
    filename = "submitted file.txt" if not depth else "evidence-" * 16 + ".txt"
    copy = tmp_path / "snapshot.zip"
    async with _site(root, monkeypatch, fresh=True) as (client, engine):
        if depth:
            monkeypatch.setattr(
                settings, "private_upload_dir", str(root / ("x" * depth) / "private")
            )
        await _sign_in(client)
        with Session(engine) as db:
            db.get(Event, event_id).state = "OPEN"
            participant = Participant(event_id=event_id, type="human", display_name="Ada")
            db.add(participant)
            db.flush()
            project = Project(
                event_id=event_id,
                proposed_by_participant_id=participant.id,
                title="Project",
                description="Evidence",
                status="approved",
            )
            db.add(project)
            db.flush()
            submission = Submission(
                event_id=event_id,
                participant_id=participant.id,
                project_id=project.id,
                version=1,
                status="draft",
            )
            db.add(submission)
            db.commit()
            prefix = f"{event_id}/{participant.id}/{submission.id}/"
            url = f"/api/submissions/{submission.id}/files"
        result = await client.post(url, files=_file(filename, b"record", "text/plain"))
        assert result.status_code == 201, result.text
        fid = result.json()["id"]
        with Session(engine) as db:
            relative = db.get(File, fid).path
        assert relative.startswith(prefix) and relative.endswith("_" + filename)
        assert "\\" not in relative
        assert len(str(Path(settings.private_upload_dir) / relative)) > 260
        download = f"{url}/{fid}"
        assert (await client.get(download)).content == b"record"
        snapshot = await client.post("/api/admin/backups")
        assert snapshot.status_code == 201, snapshot.text
        copy.write_bytes((await client.get(snapshot.json()["download_url"])).content)
        with zipfile.ZipFile(copy) as archive:
            assert archive.read(f"private/{relative}") == b"record"
        assert (await client.delete(download)).status_code == 204

    target = (root / ("y" * depth) if depth else root) / "restored"
    assert restore_backup(copy, target) == event_id
    async with _site(target, monkeypatch) as (client, _):
        await _sign_in(client)
        assert (await client.get(download)).content == b"record"
        assert (await client.delete(download)).status_code == 204


async def test_plate_rechecks_membership_after_processing(client, owner, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models.participant_member import ParticipantMember
    from app.services import images

    headers, pid, sub = owner
    process = images.process

    def change_membership(raw, effect):
        with SessionLocal() as db:
            db.query(ParticipantMember).filter_by(participant_id=pid).delete()
            db.commit()
        return process(raw, effect)

    monkeypatch.setattr(images, "process", change_membership)
    response = await client.post(
        "/api/uploads",
        files=_file("plate.png", _png(), "image/png"),
        data={"participant_id": pid, "submission_id": sub},
        headers=headers,
    )
    assert response.status_code == 403
    directory = Path(settings.upload_dir) / settings.event_id / pid / sub
    assert not list(directory.glob("*"))


async def test_original_is_private_and_retunable_after_legacy_migration(client, owner):
    from app.config import settings
    from app.database import SessionLocal
    from app.models.user import User
    from app.utils.files import migrate_private_uploads

    headers, _, _ = owner
    url = "/api/me/portrait"
    receipt = await client.post(url, headers=headers, files=_file("p.png", _png(), "image/png"))
    assert receipt.status_code == 200, receipt.text
    public_url = receipt.json()["portrait"]["url"]
    consent = await client.patch(
        "/api/me/publication", headers=headers, json={"publish_portrait": True}
    )
    assert consent.status_code == 200
    assert (await client.get(public_url)).status_code == 200
    with SessionLocal() as db:
        user = db.get(User, receipt.json()["id"])
        original = user.portrait_original_path
    private = Path(settings.private_upload_dir) / original
    assert private.read_bytes() == _png()
    legacy = Path(settings.upload_dir) / original
    assert not legacy.exists()
    private.replace(legacy)
    # An old unmigrated volume must fail closed, even before startup runs.
    assert (await client.get(f"/uploads/{original}")).status_code == 404
    migrate_private_uploads()
    migrate_private_uploads()
    assert private.read_bytes() == _png() and not legacy.exists()
    tuned = await client.patch(
        url,
        headers=headers,
        data={
            "effect": "none",
            "contrast": "1",
            "brightness": "0",
            "scale": "1",
        },
    )
    assert tuned.status_code == 200
    assert (await client.get(tuned.json()["portrait"]["url"])).status_code == 200
    assert (await client.delete(url, headers=headers)).status_code == 200
    assert not private.exists()
    assert (await client.get(tuned.json()["portrait"]["url"])).status_code == 404


async def test_legacy_files_migrate_without_overwriting_collisions(client, owner):
    from app.config import settings
    from app.database import SessionLocal
    from app.models.file import File
    from app.utils.files import migrate_private_uploads

    headers, _, sub = owner
    url = f"/api/submissions/{sub}/files"
    uploaded = await client.post(url, headers=headers, files=_file())
    fid = uploaded.json()["id"]
    with SessionLocal() as db:
        rel = db.get(File, fid).path
    private = Path(settings.private_upload_dir) / rel
    legacy = Path(settings.upload_dir) / rel
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(b"different contents")
    try:
        assert (await client.get(f"/uploads/{rel}")).status_code == 404
        with pytest.raises(FileExistsError):
            migrate_private_uploads()
        assert private.read_bytes() == b'{"k":1}'
        assert legacy.read_bytes() == b"different contents"
        private.replace(legacy)
        migrate_private_uploads()
        assert not legacy.exists()
        assert (await client.get(f"{url}/{fid}", headers=headers)).content == b'{"k":1}'
    finally:
        legacy.unlink(missing_ok=True)


@pytest.mark.parametrize(
    "mime,content",
    [
        ("image/png", b"not a picture"),
        ("image/jpeg", _png()),
        ("application/json", b"{broken}"),
        ("text/plain", b"\x00binary"),
        ("application/pdf", b"not a PDF"),
        ("application/zip", b"not a ZIP"),
    ],
)
async def test_content_must_match_declared_type(client, owner, mime, content):
    headers, _, sub = owner
    response = await client.post(
        f"/api/submissions/{sub}/files",
        headers=headers,
        files=_file("spoof", content, mime),
    )
    assert response.status_code == 415, response.text


async def test_invalid_portrait_keeps_original_and_derivative(client, owner):
    headers, _, _ = owner
    url = "/api/me/portrait"
    first = await client.post(url, headers=headers, files=_file("p.png", _png(), "image/png"))
    old = first.json()["portrait"]["url"]
    bad = await client.post(url, headers=headers, files=_file("p.png", b"broken", "image/png"))
    assert bad.status_code == 415
    assert (await client.get(old, headers=headers)).status_code == 200
    assert (
        await client.patch(
            url,
            headers=headers,
            data={
                "effect": "dither",
                "contrast": "1",
                "brightness": "0",
                "scale": "1",
            },
        )
    ).status_code == 200


async def test_bounded_reads_even_without_content_length(client, owner, monkeypatch):
    from app.routers import projects

    headers, _, sub = owner
    url = f"/api/submissions/{sub}/files"
    monkeypatch.setattr(projects, "MAX_FILE_BYTES", 6)
    exact = await client.post(url, headers=headers, files=_file("six", b"123456", "text/plain"))
    assert exact.status_code == 201
    over = await client.post(url, headers=headers, files=_file("seven", b"1234567", "text/plain"))
    assert over.status_code == 413

    async def chunks():
        yield b'--cut\r\nContent-Disposition: form-data; name="file"; filename="x"\r\n\r\n'
        for _ in range(12):
            yield b"x" * (1024 * 1024)
        pytest.fail("the oversized multipart stream was consumed in full")

    response = await client.post(
        url,
        content=chunks(),
        headers={**headers, "Content-Type": "multipart/form-data; boundary=cut"},
    )
    assert response.status_code == 413


async def test_storage_reserve_and_commit_failure_leave_no_files(client, owner, monkeypatch):
    from sqlalchemy.orm import Session

    from app.config import settings
    from app.database import SessionLocal
    from app.models.file import File

    headers, pid, sub = owner
    url = f"/api/submissions/{sub}/files"
    folder = Path(settings.private_upload_dir) / settings.event_id / pid / sub
    with monkeypatch.context() as patch:
        patch.setattr(settings, "storage_reserve_bytes", 1 << 60)
        assert (await client.post(url, headers=headers, files=_file())).status_code == 507
    assert not list(folder.glob("*"))

    def fail(_db):
        raise RuntimeError("commit refused")

    with monkeypatch.context() as patch:
        patch.setattr(Session, "commit", fail)
        with pytest.raises(RuntimeError, match="commit refused"):
            await client.post(url, headers=headers, files=_file())
    assert not list(folder.glob("*"))
    with SessionLocal() as db:
        assert db.query(File).filter_by(submission_id=sub).count() == 0


def test_roots_cannot_overlap_and_paths_cannot_escape(tmp_path):
    from pydantic import ValidationError

    from app.config import Settings
    from app.utils.files import get_upload_path

    for key in ("private_upload_dir", "backup_dir"):
        with pytest.raises(ValidationError, match="UPLOAD_DIR"):
            Settings(upload_dir=str(tmp_path), **{key: str(tmp_path / "bad")})
    for bad in ("../../app.db", "a\\..\\..\\app.db", "/db/app.db", "C:/db/app.db"):
        with pytest.raises(ValueError):
            get_upload_path(bad)


def test_interrupted_write_keeps_prior_file_and_removes_temporary(tmp_path, monkeypatch):
    import errno
    import os

    from app.utils.files import InsufficientStorage, atomic_write

    target = tmp_path / "asset"
    target.write_bytes(b"previous")

    def no_space(_fd):
        raise OSError(errno.ENOSPC, "test disk full")

    monkeypatch.setattr(os, "fsync", no_space)
    with pytest.raises(InsufficientStorage):
        atomic_write(target, b"replacement")
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [target]


def test_full_disk_when_opening_temporary_file_returns_storage_error(tmp_path, monkeypatch):
    import errno
    import tempfile

    from app.utils.files import InsufficientStorage, atomic_write

    def no_space(**_kwargs):
        raise OSError(errno.ENOSPC, "test disk full")

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", no_space)
    with pytest.raises(InsufficientStorage):
        atomic_write(tmp_path / "attachment", b"new file")
    assert not list(tmp_path.iterdir())
