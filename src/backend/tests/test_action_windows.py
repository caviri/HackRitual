"""Optional activity windows narrow, but cannot replace, lifecycle rules."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.event_site import isolated_event


@pytest.fixture
async def site(tmp_path):
    async with isolated_event(tmp_path) as event:
        yield event


async def phase(site, *, start=-2, end=-1):
    now = datetime.now(UTC)
    res = await site.client.post(
        "/api/phases",
        headers=site.admin,
        json={
            "name": "Timed action",
            "starts_at": (now + timedelta(hours=start)).isoformat(),
            "ends_at": (now + timedelta(hours=end)).isoformat(),
        },
    )
    assert res.status_code == 201
    return res.json()["id"]


async def test_extension_applies_only_to_the_named_action_and_expires(site):
    from app.models.event import Event
    from app.services.event import event_actions

    owner = await site.admit("Lina")
    pid = (await site.client.get("/api/auth/me", headers=owner)).json()["participant"]["id"]
    project = await site.client.post(
        "/api/projects",
        headers=owner,
        json={
            "title": "Weather data",
            "description": "Wind",
            "proposed_by_participant_id": pid,
        },
    )
    draft = await site.client.post(
        "/api/submissions",
        headers=owner,
        json={
            "project_id": project.json()["id"],
            "participant_id": pid,
            "title": "Wind speeds",
        },
    )
    path = "/api/submissions/" + draft.json()["id"]
    window = await phase(site)
    configured = await site.configure(
        registration_open=False,
        action_phases={"submit": window, "teams": window},
    )
    assert configured["actions"] == dict(register=False, propose=True, teams=False, submit=False)
    assert (
        await site.client.patch(path, headers=owner, json={"status": "final"})
    ).status_code == 409
    until = datetime.now(UTC) + timedelta(minutes=30)
    reason = "Electricity outage affected the room"
    extra = await site.client.post(
        "/api/admin/event/extend",
        headers=site.admin,
        json={
            "action": "submit",
            "reason": reason,
            "until": until.isoformat(),
        },
    )
    assert extra.status_code == 200
    assert extra.json()["actions"] == dict(register=False, propose=True, teams=False, submit=True)
    assert reason not in (await site.client.get("/api/event")).text
    timing = extra.json()["action_windows"]["submit"]
    assert datetime.fromisoformat(timing["extended_until"]) == until
    assert (await site.client.patch(path, headers=owner, json={"status": "final"})).is_success
    assert (
        await site.client.post("/api/teams", headers=owner, json={"display_name": "Late"})
    ).status_code == 400
    audit = (await site.client.get("/api/admin/event/audit", headers=site.admin)).json()
    assert any(e["metadata"].get("reason") == reason for e in audit)
    with site.db() as db:
        event = db.query(Event).one()
        assert event_actions(db, event, now=until - timedelta(seconds=1))["submit"]
        assert not event_actions(db, event, now=until)["submit"]
    assert (
        await site.client.post(
            "/api/admin/event/state", headers=site.admin, json={"state": "FROZEN"}
        )
    ).is_success
    assert not (await site.client.get("/api/event")).json()["actions"]["submit"]


async def test_binding_validation_remapping_and_automatic_cutoff(site, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "auto_transitions", True)
    window = await phase(site)
    other = await phase(site, start=2, end=4)
    bad = await site.client.patch(
        "/api/admin/event/config",
        headers=site.admin,
        json={"action_phases": {"register": "unknown"}},
    )
    assert bad.status_code == 422
    await site.configure(action_phases={"register": window, "propose": other})
    assert (
        await site.client.delete(f"/api/phases/{window}", headers=site.admin)
    ).status_code == 409
    assert (
        await site.client.post(
            "/api/applications", json={"name": "Late", "email": "late@example.com"}
        )
    ).status_code == 409
    body = {"action": "register", "reason": "Late train"}
    for offset in (-3, 72):
        res = await site.client.post(
            "/api/admin/event/extend",
            headers=site.admin,
            json={
                **body,
                "until": (datetime.now(UTC) + timedelta(hours=offset)).isoformat(),
            },
        )
        assert res.status_code == 422
    body.update(until=(datetime.now(UTC) + timedelta(hours=6)).isoformat())
    assert (
        await site.client.post("/api/admin/event/extend", headers=site.admin, json=body)
    ).status_code == 200
    modified = await site.configure(action_phases={"register": other})
    assert not modified["actions"]["register"]
    assert modified["action_windows"]["register"]["extended_until"] is None
    assert (
        await site.client.delete(f"/api/phases/{window}", headers=site.admin)
    ).status_code == 204


async def test_closed_registration_rejects_new_agent_credentials(site):
    owner = await site.admit("Robin")
    await site.configure(registration_open=False)
    res = await site.client.post("/api/agents", headers=owner, json={"name": "New agent"})
    assert res.status_code == 409
