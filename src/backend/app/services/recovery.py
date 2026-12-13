"""Offline recovery. No running app, loaded settings or production database needed."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from app.utils.files import is_public_image, storage_path

SCHEMA = "hackritual.backup.v1"
DB_ENTRY = "db/app.db"
MANIFEST_LIMIT = 16 * 1024 * 1024


class BackupError(RuntimeError):
    """The snapshot could not be created or restored safely."""


def check_database(path: Path, event_id: str, files: dict) -> None:
    """Require a sound SQLite snapshot and every referenced local asset."""
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise BackupError("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise BackupError("SQLite foreign key check failed")
        row = db.execute("SELECT config_json FROM events WHERE id = ?", (event_id,)).fetchone()
        if row is None:
            raise BackupError("event is missing from SQLite")
        scorer = json.loads(row[0] or "{}").get("scorer")
        if scorer and scorer.get("type") == "wasm":
            name = scorer["path"]
            module = files.get(f"scoring/{name}")
            if not module or name != f"{module['sha256']}.wasm":
                raise BackupError("active scorer is missing or damaged")
            if scorer.get("version") != f"wasm:sha256:{module['sha256']}":
                raise BackupError("active scorer version does not match the module")
        for relative, digest, size in db.execute("SELECT path, sha256, size_bytes FROM files"):
            relative = relative.replace("\\", "/")
            folder = "uploads" if is_public_image(relative) else "private"
            item = files.get(f"{folder}/{relative}")
            if not item or item["sha256"] != digest or item["size_bytes"] != size:
                raise BackupError("a submission file is missing or damaged")
        for image, original in db.execute(
            "SELECT portrait_path, portrait_original_path FROM users"
        ):
            if image and f"uploads/{image}" not in files:
                raise BackupError("processed portrait is missing")
            if original and f"private/{original}" not in files:
                raise BackupError("portrait original is missing")


def _unpack(archive: zipfile.ZipFile, root: Path) -> str:
    if archive.getinfo("manifest.json").file_size > MANIFEST_LIMIT:
        raise BackupError("oversized manifest")
    manifest = json.loads(archive.read("manifest.json"))
    if manifest["schema"] != SCHEMA:
        raise BackupError("unsupported backup schema")
    files = manifest["files"]
    names = archive.namelist()
    if (
        len(set(names)) != len(names)
        or set(names) != {*files, "manifest.json"}
        or DB_ENTRY not in files
    ):
        raise BackupError("archive inventory does not match the manifest")
    required = sum(item.file_size for item in archive.infolist())
    if shutil.disk_usage(root).free < required:
        raise BackupError("insufficient space for recovery")
    for name, record in files.items():
        if "\\" in name or (
            name != DB_ENTRY and not name.startswith(("uploads/", "private/", "scoring/"))
        ):
            raise BackupError("unexpected archive path")
        relative = "app.db" if name == DB_ENTRY else name
        target = storage_path(root, relative)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = archive.getinfo(name)
        if info.file_size != record["size_bytes"]:
            raise BackupError("archive size mismatch")
        digest = hashlib.sha256()
        # Never extract arbitrary paths, links or permissions from a ZIP.
        with archive.open(info) as src, target.open("xb") as dst:
            while chunk := src.read(1024 * 1024):
                digest.update(chunk)
                dst.write(chunk)
        if digest.hexdigest() != record["sha256"]:
            raise BackupError("archive checksum mismatch")
    check_database(root / "app.db", manifest["event_id"], files)
    return manifest["event_id"]


def restore_backup(archive: Path, target: Path) -> str:
    """Stage and verify a private copy, then publish to a new or empty directory."""
    if target.is_symlink() or (target.exists() and (not target.is_dir() or any(target.iterdir()))):
        raise BackupError("restore destination must be new or empty")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".restore-") as work:
            root = Path(work) / "data"
            root.mkdir(mode=0o700)
            with zipfile.ZipFile(archive) as source:
                event_id = _unpack(source, root)
            if target.exists():
                target.rmdir()  # succeeds only if still empty
            root.rename(target)
            return event_id
    except BackupError:
        raise
    except (
        KeyError,
        TypeError,
        AttributeError,
        ValueError,
        OSError,
        RuntimeError,
        zipfile.BadZipFile,
        sqlite3.DatabaseError,
    ) as exc:
        raise BackupError("invalid or unreadable archive") from exc
