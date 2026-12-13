"""One receipt per event, actor, operation and client-chosen request key.

The receipt commits with the resource. Replays resolve the resource through
the normal access checks so rotating keys or leaving a team takes effect.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Annotated, TypeVar

from fastapi import Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, reserve_write
from app.models.receipt import Receipt

IdempotencyKey = Annotated[
    str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$")
]
T = TypeVar("T", bound=Base)


def _digest(data: object) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@dataclass(frozen=True)
class RequestReceipt:
    key_hash: str
    body_hash: str

    @classmethod
    def start(
        cls, db: Session, key: str | None, actor: str, operation: str, payload: BaseModel
    ) -> RequestReceipt:
        reserve_write(db)
        if key is None:
            return cls("", "")
        key_hash = _digest([settings.event_id, actor, operation, key])
        return cls(key_hash, _digest([key, payload.model_dump(mode="json")]))

    def replay(self, db: Session, model: type[T]) -> T | None:
        receipt = db.get(Receipt, self.key_hash) if self.key_hash else None
        if not receipt:
            return None
        if receipt.body_hash != self.body_hash:
            raise HTTPException(409, "This request key has already been used for different data.")
        row = db.get(model, receipt.resource_id)
        if not row:
            raise HTTPException(409, "The original record no longer exists.")
        return row

    def record(self, db: Session, resource_id: str) -> None:
        if self.key_hash:
            db.add(
                Receipt(key_hash=self.key_hash, body_hash=self.body_hash, resource_id=resource_id)
            )
