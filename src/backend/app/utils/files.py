"""Storage for public PNG derivatives and private, owner-gated originals."""

from __future__ import annotations

import errno
import hashlib
import os
import re
import shutil
import tempfile
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

# The single process snapshots SQLite and its files together. File mutations
# take this same lock from their final state check through the DB commit.
storage_lock = threading.RLock()

# The legacy image pipeline and the demo seeder chose these names. Private
# attachments always have a UUID and underscore before the client filename.
_PUBLIC_IMAGE = re.compile(
    r"(?:portraits/[\w-]+/processed-|participants/[\w-]+/crest-|projects/[\w-]+/cover-"
    r"|[\w-]+/[\w-]+/[\w-]+/)(?:[a-f0-9]{12}|[a-f0-9]{32})\.png"
)


def is_public_image(path: str) -> bool:
    return _PUBLIC_IMAGE.fullmatch(path.replace("\\", "/")) is not None


def storage_root(root: str | Path) -> Path:
    """Use an absolute, long-path-capable root for Windows file I/O and walks.

    Apply the extended prefix only to the resolved local root. Database
    references and ZIP member names remain portable relative paths.
    """
    base = Path(root).resolve()
    if os.name != "nt":
        return base
    name = str(base)
    if name.startswith("\\\\?\\"):
        return base
    if name.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + name[2:])
    return Path("\\\\?\\" + name)


def storage_path(root: str | Path, relative: str) -> Path:
    """Confine portable database and archive paths to their own tree."""
    parts = relative.replace("\\", "/").split("/")
    if any(part in ("", ".", "..") or ":" in part or "\0" in part for part in parts):
        raise ValueError("invalid storage path")
    base = storage_root(root)
    target = base.joinpath(*parts)
    if target.resolve() != target:
        raise ValueError("symlinks are not allowed in storage paths")
    return target


def get_upload_path(path: str) -> Path:
    """Resolve both old and new relative paths. Never fall back to the public tree."""
    from app.config import settings

    root = settings.upload_dir if is_public_image(path) else settings.private_upload_dir
    return storage_path(root, path)


class InsufficientStorage(OSError):
    """A write would consume the space reserved for the database."""


def require_space(directory: Path, size: int) -> None:
    from app.config import settings

    if shutil.disk_usage(directory).free < size + settings.storage_reserve_bytes:
        raise InsufficientStorage("insufficient space for this write")


def atomic_write(path: Path, data: bytes) -> None:
    """Publish only a complete file. Keep the previous copy on failure."""
    tmp = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        require_space(path.parent, len(data))
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        tmp.replace(path)
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise InsufficientStorage("storage is full") from exc
        raise
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


@contextmanager
def new_uploads():
    """Clean up newly created files if the associated database write fails."""
    created: list[Path] = []

    def write(path: Path, data: bytes) -> None:
        if path.exists():
            raise FileExistsError(path)
        atomic_write(path, data)
        created.append(path)

    try:
        yield write
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def save_upload(
    data: bytes,
    filename: str,
    mime_type: str,
    submission_id: str,
    participant_id: str,
    event_id: str,
    *,
    write=atomic_write,
) -> dict:
    """Store one private attachment and return the corresponding File fields."""
    from app.config import settings

    file_id = str(uuid.uuid4())
    name = filename.replace("\\", "/").split("/")[-1]
    name = re.sub(r'[\x00-\x1f<>:"|?*]', "_", name).strip(" .") or "file"
    name = name.encode("utf-8")[:180].decode("utf-8", "ignore")
    relative = f"{event_id}/{participant_id}/{submission_id}/{file_id}_{name}"
    write(storage_path(settings.private_upload_dir, relative), data)
    return {
        "id": file_id,
        "submission_id": submission_id,
        "path": relative,
        "mime_type": mime_type,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def delete_upload(path: str) -> bool:
    try:
        get_upload_path(path).unlink()
        return True
    except FileNotFoundError:
        return False


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def migrate_private_uploads() -> None:
    """Move legacy originals and attachments without rewriting their DB paths.

    A cross-volume copy can be interrupted after publication. Only discard a
    second copy when both hashes agree. A conflict needs operator inspection.
    """
    from app.config import settings

    public = storage_root(settings.upload_dir)
    private = storage_root(settings.private_upload_dir)
    private.mkdir(mode=0o700, parents=True, exist_ok=True)
    for source in public.rglob("*"):
        if source.is_symlink() or not source.is_file():
            continue
        rel = source.relative_to(public)
        original = (
            len(rel.parts) == 3 and rel.parts[0] == "portraits" and rel.name.startswith("original")
        )
        attachment = len(rel.parts) == 4 and not is_public_image(rel.as_posix())
        if not (original or attachment):
            continue
        dest = storage_path(private, rel.as_posix())
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not dest.exists():
            try:
                source.rename(dest)
                continue
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise
            require_space(dest.parent, source.stat().st_size)
            with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=".part", delete=False) as out:
                tmp = Path(out.name)
            try:
                shutil.copyfile(source, tmp)
                tmp.replace(dest)
            finally:
                tmp.unlink(missing_ok=True)
        if file_digest(source) != file_digest(dest):
            raise FileExistsError(f"conflicting private upload: {rel}")
        source.unlink()
