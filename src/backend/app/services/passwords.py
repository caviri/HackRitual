"""Issue readable access keys once. Only the keyed lookup survives in SQLite.

The password is the sole identifier at login, so a lookup must be deterministic.
Keep the secret separate from the database and keep the failed-login throttle.
"""

from __future__ import annotations

import hmac
import logging
import os
import secrets
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import settings

logger = logging.getLogger(__name__)

# Short, unambiguous, lowercase words — easy to read aloud and to retype.
WORDS = (
    "amber", "anvil", "arrow", "ashen", "aster", "birch", "blade", "bloom",
    "bolt", "briar", "brook", "candle", "cedar", "chime", "cinder", "cliff",
    "cloud", "clover", "coal", "comet", "coral", "crane", "crow", "crypt",
    "dawn", "delta", "drift", "dusk", "ember", "fable", "falcon", "fern",
    "field", "flint", "forge", "fox", "frost", "gale", "garnet", "glade",
    "gleam", "glyph", "grove", "hare", "hawk", "hazel", "heron", "hollow",
    "ibis", "iris", "ivory", "ivy", "jasper", "juniper", "kestrel", "knoll",
    "lantern", "larch", "lark", "lichen", "linden", "lotus", "lumen", "lynx",
    "maple", "marsh", "meadow", "mist", "moss", "moth", "newt", "north",
    "oak", "ochre", "onyx", "opal", "orchid", "osprey", "otter", "owl",
    "pebble", "pine", "plume", "pond", "poppy", "prism", "quail", "quartz",
    "quill", "raven", "reed", "ridge", "river", "robin", "rowan", "rune",
    "sable", "sage", "shale", "shore", "sigil", "slate", "sparrow", "spire",
    "spruce", "stone", "storm", "swift", "thistle", "thorn", "tide", "torch",
    "trout", "tulip", "umber", "vale", "vesper", "violet", "vixen", "wander",
    "wave", "willow", "wren", "yarrow", "zephyr",
)


@lru_cache
def _local_secret(db_path: str) -> str:
    """Persist a private random secret for deployments upgraded without one."""
    if db_path == ":memory:":
        return secrets.token_hex(32)
    path = Path(f"{Path(db_path).resolve()}.access-secret")
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        secret = path.read_text(encoding="ascii").strip()
        if len(secret) != 64 or any(char not in "0123456789abcdef" for char in secret):
            raise RuntimeError(f"Invalid key file at {path}. Restore it or set ACCESS_KEY_SECRET.")
        return secret

    secret = secrets.token_hex(32)
    with os.fdopen(fd, "w", encoding="ascii") as file:
        file.write(secret)
        file.flush()
        os.fsync(file.fileno())
    logger.warning("Generated ACCESS_KEY_SECRET at %s. Back it up separately.", path)
    return secret


def access_key_verifier(password: str, *, db_path: str | None = None) -> str:
    """HMAC-SHA256 of the same normalized input accepted at the gate."""
    secret = settings.access_key_secret or _local_secret(db_path or settings.db_path)
    return hmac.digest(secret.encode(), password.strip().lower().encode(), "sha256").hex()


def generate_password() -> str:
    """Return a fresh `word-word-NNNN` access password."""
    a = secrets.choice(WORDS)
    b = secrets.choice(WORDS)
    n = secrets.randbelow(9000) + 1000
    return f"{a}-{b}-{n}"


def generate_unique_password(db: Session) -> str:
    """Generate an unused key. A unique verifier index covers races."""
    from app.models.user import User

    password = generate_password()
    while (
        db.query(User.id).filter(User.access_key_verifier == access_key_verifier(password)).first()
    ):
        password = generate_password()
    return password


def recipient_is_waiting(db: Session, user_id: str) -> bool:
    """A credential message must only promise a seat once one is available."""
    from app.services.participants import get_user_participants

    return any(
        person.is_waiting
        for person in get_user_participants(db, user_id)
        if person.event_id == settings.event_id and person.type == "human"
    )
