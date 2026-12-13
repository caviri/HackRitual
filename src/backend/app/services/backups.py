"""Consistent online snapshots and bounded rotation for the single event process."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
import zipfile
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from app.config import settings
from app.services.recovery import DB_ENTRY, MANIFEST_LIMIT, SCHEMA, BackupError, check_database
from app.utils.files import (
    InsufficientStorage,
    require_space,
    storage_lock,
    storage_path,
    storage_root,
)

logger = logging.getLogger(__name__)
_snapshot_lock = threading.Lock()
_TIMESTAMP = "%Y%m%dT%H%M%S%fZ"


class BackupBusy(BackupError):
    pass


def _prefix() -> str:
    event = hashlib.sha256(settings.event_id.encode()).hexdigest()[:12]
    return f"hackritual-{event}-"


def _archives() -> Iterator[tuple[Path, datetime]]:
    """Ignore unrelated ZIPs, staging directories and other events."""
    prefix = _prefix()
    for path in sorted(Path(settings.backup_dir).glob(f"{prefix}*.zip"), reverse=True):
        if path.is_symlink() or not path.is_file():
            continue
        stamp = path.stem.removeprefix(prefix)
        if not re.fullmatch(r"\d{8}T\d{12}Z", stamp):
            continue
        try:
            created = datetime.strptime(stamp, _TIMESTAMP).replace(tzinfo=UTC)
        except ValueError:
            continue
        yield path, created


def _entry(path: Path, created: datetime) -> dict:
    return {
        "name": path.name,
        "created_at": created,
        "size_bytes": path.stat().st_size,
        "download_url": f"/api/admin/backups/{path.name}/download",
    }


def backup_status() -> dict:
    backups = [_entry(path, created) for path, created in _archives()]
    age = None
    if backups:
        age = max(0, int((datetime.now(UTC) - backups[0]["created_at"]).total_seconds()))
    return {
        "backups": backups,
        "age_seconds": age,
        "interval_minutes": settings.backup_interval_minutes,
        "retention": settings.backup_retention,
        "scheduled": bool(
            settings.enable_worker and not settings.demo_stages and settings.backup_interval_minutes
        ),
    }


def backup_path(name: str) -> Path | None:
    return next((path for path, _ in _archives() if path.name == name), None)


def snapshot_sqlite(destination: Path) -> None:
    """Use SQLite's online backup API, including committed WAL pages."""
    uri = Path(settings.db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as source:
        pages = source.execute("PRAGMA page_count").fetchone()[0]
        size = source.execute("PRAGMA page_size").fetchone()[0]
        require_space(destination.parent, pages * size)
        with closing(sqlite3.connect(destination)) as target:
            source.backup(target, pages=256)


def asset_paths() -> Iterator[tuple[str, Path]]:
    """Keep the event's files, never the containing volume or its key material."""
    roots = {
        "uploads": storage_root(settings.upload_dir),
        "private": storage_root(settings.private_upload_dir),
        "scoring": storage_root(Path(settings.db_path).resolve().parent / "scoring"),
    }
    for area, root in roots.items():
        for path in root.rglob("*"):
            if path.is_symlink() or not path.is_file():
                continue
            relative = path.relative_to(root)
            if area == "scoring" and path.suffix != ".wasm":
                continue
            if any(part.startswith(".") for part in relative.parts):
                continue
            if len(relative.parts) == 1 and path.name.endswith(".access-secret"):
                continue
            if path.name.startswith("tmp") and path.suffix == ".part":
                continue
            yield f"{area}/{relative.as_posix()}", storage_path(root, relative.as_posix())


def write_member(archive: zipfile.ZipFile, name: str, path: Path) -> dict:
    """Hash exactly the bytes copied into the ZIP, in bounded memory."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as src, archive.open(name, "w", force_zip64=True) as dst:
        while chunk := src.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
            dst.write(chunk)
    return {"size_bytes": size, "sha256": digest.hexdigest()}


def _snapshot(work: Path) -> dict:
    db = work / "app.db"
    partial = work / "backup.part"
    with storage_lock:
        created = datetime.now(UTC)
        snapshot_sqlite(db)
        paths = [(DB_ENTRY, db), *asset_paths()]
        # Budget the uncompressed data and ZIP/manifest overhead before writing.
        require_space(work, sum(path.stat().st_size + 1024 for _, path in paths))
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            files = {name: write_member(archive, name, path) for name, path in paths}
            manifest = json.dumps(
                {
                    "schema": SCHEMA,
                    "event_id": settings.event_id,
                    "created_at": created.isoformat(),
                    "version": settings.app_version,
                    "files": files,
                }
            ).encode()
            if len(manifest) > MANIFEST_LIMIT:
                raise BackupError("snapshot inventory exceeds the recovery limit")
            archive.writestr("manifest.json", manifest)

    check_database(db, settings.event_id, files)
    with zipfile.ZipFile(partial) as archive:
        if archive.testzip():
            raise BackupError("archive integrity check failed")
    with partial.open("r+b") as stream:
        os.fsync(stream.fileno())
    partial.chmod(0o600)
    final = work.parent / f"{_prefix()}{created.strftime(_TIMESTAMP)}.zip"
    partial.replace(final)
    # Rotate only after a verified snapshot has been published atomically.
    for path, _ in list(_archives())[settings.backup_retention :]:
        try:
            path.unlink()
        except OSError:
            logger.warning("Could not prune completed backup %s", path.name)
    return _entry(final, created)


def create_backup() -> dict:
    """Create a complete snapshot or leave the previous set intact."""
    if not _snapshot_lock.acquire(blocking=False):
        raise BackupBusy("a backup is already running")
    try:
        root = Path(settings.backup_dir)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root, prefix=".snapshot-") as work:
            return _snapshot(Path(work))
    except InsufficientStorage:
        raise
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise InsufficientStorage("storage is full") from exc
        raise BackupError("snapshot storage is unavailable") from exc
    except (sqlite3.DatabaseError, zipfile.BadZipFile, ValueError, KeyError) as exc:
        raise BackupError("could not verify the snapshot") from exc
    finally:
        _snapshot_lock.release()


def run_due_backup() -> dict | None:
    """Catch up after a restart, avoiding duplicate snapshots within the interval."""
    interval = settings.backup_interval_minutes
    if not interval:
        return None
    age = backup_status()["age_seconds"]
    if age is not None and age < interval * 60:
        return None
    uri = Path(settings.db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        event = db.execute("SELECT state FROM events WHERE id = ?", (settings.event_id,)).fetchone()
    if event and event[0] in ("DRAFT", "OPEN", "FROZEN"):
        return create_backup()
    return None


async def backup_loop(stop: asyncio.Event) -> None:
    """Keep blocking I/O off the event loop. Finish in-flight snapshots on shutdown."""
    while not stop.is_set():
        try:
            await asyncio.to_thread(run_due_backup)
        except BackupBusy:
            pass
        except Exception:
            logger.exception("Scheduled backup failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            pass
