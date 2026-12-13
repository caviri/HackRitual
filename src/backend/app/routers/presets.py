"""Public presentation defaults. Only the local CLI can apply a preset."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.presets import PublicPreset
from app.services.event import get_event, load_config

router = APIRouter(prefix="/api/event", tags=["event"])


@router.get("/preset")
def public_preset(db: Session = Depends(get_db)) -> PublicPreset | None:
    data = load_config(get_event(db)).get("public_preset")
    return PublicPreset.model_validate(data) if data else None
