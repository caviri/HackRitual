"""Apply a preset to one draft. A keeper's later edits take precedence."""

import hashlib
import json
from dataclasses import dataclass, field
from uuid import uuid4

from sqlalchemy.orm import Session

from app.config import settings
from app.database import active_demo_stage, reserve_write
from app.models.event import Event
from app.models.page import Page
from app.schemas.presets import EventPreset
from app.services.audit import log_action
from app.services.event import DEFAULT_CONFIG, dump_config, utc


class PresetError(ValueError):
    pass


@dataclass
class PresetReport:
    changed: list[str] = field(default_factory=list)
    preserved: list[str] = field(default_factory=list)


def _fingerprint(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def apply_preset(db: Session, preset: EventPreset, *, dry_run: bool) -> PresetReport:
    """Caller commits. A preview performs no writes, including on an empty event."""
    if settings.demo_stages or active_demo_stage.get() is not None:
        raise PresetError("Cannot apply a preset in demo mode.")
    if not dry_run:
        reserve_write(db)
    event = db.get(Event, settings.event_id, populate_existing=True)
    if event is None:
        if db.query(Event.id).first():
            raise PresetError("EVENT_ID does not match the event in this database.")
        event = Event(
            id=settings.event_id,
            title=settings.event_title,
            type=settings.event_type,
            start_at=utc(settings.event_start),
            end_at=utc(settings.event_end),
            state="DRAFT",
        )
    if event.state != "DRAFT":
        raise PresetError("Presets can only be applied in DRAFT.")

    # The normal reader can fall back to defaults on a damaged JSON blob.
    # An importer must leave that blob intact for recovery.
    try:
        config = {**DEFAULT_CONFIG, **json.loads(event.config_json or "{}")}
    except (TypeError, ValueError) as exc:
        raise PresetError("Cannot read the stored event configuration.") from exc
    stamps = config.setdefault("_preset_fingerprints", {})
    public = config.setdefault("public_preset", {})
    if not isinstance(stamps, dict) or not isinstance(public, dict):
        raise PresetError("Cannot read the stored preset configuration.")
    report = PresetReport()

    def replace(key: str, actual: object, proposed: object, initial: object = None) -> bool:
        # No prior import means only a default field or an absent page is ours.
        expected = stamps.get(key, _fingerprint(initial))
        if _fingerprint(actual) != expected:
            report.preserved.append(key)
            return False
        if key in stamps and actual == proposed:
            return False
        stamps[key] = _fingerprint(proposed)
        report.changed.append(key)
        return True

    if replace("title", event.title, preset.title, settings.event_title) and not dry_run:
        event.title = preset.title
    for name, value in preset.features.model_dump().items():
        if replace(name, config[name], value, DEFAULT_CONFIG[name]):
            config[name] = value
    for name, value in preset.public.model_dump().items():
        if replace(f"public.{name}", public.get(name), value):
            public[name] = value

    for order, spec in enumerate(preset.pages):
        page = db.query(Page).filter((Page.slug == spec.slug) | (Page.id == spec.slug)).first()
        # Include identity, visibility and linkage so a removed, hidden, moved
        # or replaced page is never accidentally republished.
        new = {
            **spec.model_dump(),
            "id": page.id if page else str(uuid4()),
            "event_id": event.id,
            "visible": True,
            "order": order,
            "phase_id": None,
        }
        old = {k: getattr(page, k) for k in new} if page else None
        if not replace(f"page.{spec.slug}", old, new) or dry_run:
            continue
        if page is None:
            db.add(Page(**new))
        else:
            page.title, page.content, page.order = spec.title, spec.content, order

    if report.changed and not dry_run:
        event.config_json = dump_config(config)
        db.add(event)
        log_action(
            db,
            "event.preset_applied",
            target_type="event",
            target_id=event.id,
            metadata={"changed": len(report.changed), "preserved": len(report.preserved)},
        )
    return report
