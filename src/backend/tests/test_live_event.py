"""Exercise the event gates through the same endpoints as a participant."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from tests.test_event import _make_user, _reset_event
from tests.test_submissions import _headers, _make_participant, _make_project


@pytest.fixture(autouse=True)
def live_event():
    from app.database import SessionLocal
    from app.models.event import Event

    event_id = _reset_event("OPEN")
    with SessionLocal() as db:
        event = db.get(Event, event_id)
        times = event.start_at, event.end_at
    yield
    _reset_event("OPEN")
    with SessionLocal() as db:
        event = db.get(Event, event_id)
        event.start_at, event.end_at = times
        db.commit()


@pytest.fixture
def keeper():
    return _headers(_make_user("admin"))


@pytest.fixture
def member():
    token, participant_id = _make_participant()
    return _headers(token), {
        "project_id": _make_project(participant_id),
        "participant_id": participant_id,
        "title": "The open notebook",
    }


def application():
    return {"email": f"{uuid4()}@example.test", "name": "Test applicant"}


async def offer(client, member):
    headers, body = member
    response = await client.post("/api/submissions", headers=headers, json=body)
    assert response.status_code == 201
    return f"/api/submissions/{response.json()['id']}"


@pytest.mark.parametrize("state", ["DRAFT", "OPEN", "FROZEN", "FINAL", "ARCHIVED"])
async def test_closed_registration_never_creates_a_petition_or_profile(client, keeper, state):
    from app.database import SessionLocal
    from app.models.application import Application

    _reset_event(state, '{"registration_open": false}' if state in {"OPEN", "DRAFT"} else None)
    payload = application()
    reply = await client.post("/api/applications", json=payload)
    assert reply.status_code == 409
    assert (await client.get("/api/event")).json()["actions"]["register"] is False
    profile = await client.post(
        "/api/participants",
        headers=_headers(_make_user()),
        json={"display_name": "Late arrival", "type": "human"},
    )
    assert profile.status_code in (400, 409)
    with SessionLocal() as db:
        assert db.query(Application).filter_by(email=payload["email"]).count() == 0


async def test_closing_intake_does_not_close_the_team_desk(client, keeper):
    r = await client.patch(
        "/api/admin/event/config", headers=keeper, json={"registration_open": False}
    )
    assert r.status_code == 200
    assert r.json()["actions"] == dict(register=False, teams=True, submit=True, propose=True)
    token, _ = _make_participant()
    made = await client.post("/api/teams", headers=_headers(token), json={"display_name": "Poets"})
    assert made.status_code == 201


async def test_profile_reports_solo_and_team_memberships(client, member):
    headers, body = member
    team = await client.post("/api/teams", headers=headers, json={"display_name": "Poets"})
    me = (await client.get("/api/auth/me", headers=headers)).json()
    assert {p["id"] for p in me["participants"]} == {body["participant_id"], team.json()["id"]}
    assert me["participant"]["id"] == body["participant_id"]
    captain = next(p for p in me["participants"] if p["id"] == team.json()["id"])
    assert captain["role_in_team"] == "captain"


@pytest.mark.parametrize("state", ["DRAFT", "FROZEN", "FINAL", "ARCHIVED"])
async def test_a_form_left_open_cannot_change_work_after_closure(client, member, state):
    path = await offer(client, member)
    headers, body = member
    _reset_event(state)
    for patch in ({"title": "Too late"}, {"status": "final"}, {"status": "withdrawn"}):
        r = await client.patch(path, headers=headers, json=patch)
        assert r.status_code == 409, patch
    saved = (await client.get(path, headers=headers)).json()
    assert saved["status"] == "draft" and saved["title"] == body["title"]


async def test_frozen_clock_rejects_edits_even_between_scheduler_ticks(client, member, monkeypatch):
    from app.config import settings
    from app.database import SessionLocal
    from app.models.event import Event

    path = await offer(client, member)
    monkeypatch.setattr(settings, "auto_transitions", True)
    with SessionLocal() as db:
        event = db.get(Event, settings.event_id)
        event.end_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    r = await client.patch(path, headers=member[0], json={"status": "final"})
    assert r.status_code == 409
    assert not (await client.get("/api/event")).json()["actions"]["submit"]


async def test_utc_roundtrip_and_consistent_phase_validation(client, keeper):
    date = "2030-02-01T"
    start, end = date + "13:00:00+02:00", date + "11:30:00Z"
    event = await client.patch(
        "/api/admin/event/meta", headers=keeper, json={"start": start, "end": end}
    )
    assert event.status_code == 200
    assert datetime.fromisoformat(event.json()["start"]) == datetime.fromisoformat(
        date + "11:00:00Z"
    )
    phase = await client.post(
        "/api/phases", headers=keeper, json={"name": "Build", "starts_at": start, "ends_at": end}
    )
    assert phase.status_code == 201
    assert datetime.fromisoformat(phase.json()["starts_at"]) == datetime.fromisoformat(start)
    invalid = await client.post(
        "/api/phases",
        headers=keeper,
        json={"name": "Backwards", "starts_at": end, "ends_at": start},
    )
    assert invalid.status_code == 422


async def test_receipt_replay_is_atomic_and_scoped(client, member):
    from app.database import SessionLocal
    from app.models.audit_log import AuditLog
    from app.models.submission import Submission

    headers, body = member
    headers = {**headers, "Idempotency-Key": str(uuid4())}
    first, second = await asyncio.gather(
        *(client.post("/api/submissions", headers=headers, json=body) for _ in range(2))
    )
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    with SessionLocal() as db:
        assert db.query(Submission).filter_by(participant_id=body["participant_id"]).count() == 1
        assert (
            db.query(AuditLog)
            .filter_by(target_id=first.json()["id"], action="submission.offered")
            .count()
            == 1
        )
    changed = await client.post(
        "/api/submissions", headers=headers, json={**body, "title": "Other"}
    )
    assert changed.status_code == 409
    _reset_event("FROZEN")
    replay = await client.post("/api/submissions", headers=headers, json=body)
    assert replay.json()["id"] == first.json()["id"]


async def test_distinct_concurrent_offers_get_distinct_versions(client, member):
    headers, body = member
    replies = await asyncio.gather(
        *(client.post("/api/submissions", headers=headers, json=body) for _ in range(3))
    )
    assert sorted(r.json()["version"] for r in replies) == [1, 2, 3]


async def test_retries_return_one_receipt_for_each_kind_of_write(client, member):
    headers, body = member
    key = {"Idempotency-Key": str(uuid4())}
    cases = [
        ("/api/applications", key, application()),
        ("/api/teams", {**headers, **key}, {"display_name": "One team"}),
        (
            "/api/projects",
            {**headers, **key},
            {
                "title": "One project",
                "description": "demo",
                "proposed_by_participant_id": body["participant_id"],
            },
        ),
    ]
    for path, h, payload in cases:
        first = await client.post(path, headers=h, json=payload)
        second = await client.post(path, headers=h, json=payload)
        assert first.status_code == second.status_code == 201, path
        assert first.json() == second.json()
    other = await client.post(
        "/api/teams", headers={**_headers(_make_user()), **key}, json={"display_name": "One team"}
    )
    assert (
        other.json()["id"]
        != (
            await client.post(
                "/api/teams", headers={**headers, **key}, json={"display_name": "One team"}
            )
        ).json()["id"]
    )


@pytest.mark.parametrize("change", ["text", "attachment", "remove"])
async def test_hand_in_only_the_reviewed_draft(client, member, change):
    path = await offer(client, member)
    headers, _ = member
    attachment = {"file": ("proof.txt", b"the evidence", "text/plain")}
    if change == "remove":
        assert (
            await client.post(path + "/files", files=attachment, headers=headers)
        ).status_code == 201
    review = await client.get(path + "/review", headers=headers)
    assert review.status_code == 200
    assert "no-store" in review.headers["cache-control"]
    assert review.json()["submission"]["version"] == 1
    revision = review.json()["revision"]
    assert (await client.get(path + "/review", headers=headers)).json()["revision"] == revision
    assert (await client.get(path + "/review")).status_code == 401
    stranger = _headers(_make_user())
    assert (await client.get(path + "/review", headers=stranger)).status_code == 403

    if change == "text":
        edited = await client.patch(path, headers=headers, json={"result": "revised"})
        assert edited.status_code == 200
    elif change == "attachment":
        saved = await client.post(path + "/files", headers=headers, files=attachment)
        assert saved.status_code == 201
    else:
        file_id = review.json()["files"][0]["id"]
        assert (await client.delete(f"{path}/files/{file_id}", headers=headers)).status_code == 204
    for patch in ({"status": "final"}, {"title": "stale edit"}):
        response = await client.patch(
            path, headers=headers, json={**patch, "expected_revision": revision}
        )
        assert response.status_code == 409
    fresh = (await client.get(path + "/review", headers=headers)).json()
    assert fresh["submission"]["status"] == "draft"
    assert fresh["submission"]["title"] != "stale edit"
    assert fresh["revision"] != revision
    assert len(fresh["files"]) == (1 if change == "attachment" else 0)
    hand_in = {"expected_revision": fresh["revision"], "status": "final"}
    changed = await client.patch(path, headers=headers, json={**hand_in, "title": "unreviewed"})
    assert changed.status_code == 422
    assert (await client.patch(path, headers=headers, json=hand_in)).json()["status"] == "final"


async def test_only_an_active_owner_may_submit(client, member):
    from app.database import SessionLocal
    from app.models.participant import Participant

    headers, body = member
    other = await client.post("/api/submissions", headers=_headers(_make_user()), json=body)
    assert other.status_code == 403
    with SessionLocal() as db:
        db.get(Participant, body["participant_id"]).is_waiting = True
        db.commit()
    waiting = await client.post("/api/submissions", headers=headers, json=body)
    assert waiting.status_code == 403


@pytest.mark.parametrize("change", ["disabled", "waiting", "rejected"])
async def test_existing_draft_rechecks_eligibility_before_every_write(client, member, change):
    from app.database import SessionLocal
    from app.models.participant import Participant
    from app.models.project import Project

    path = await offer(client, member)
    headers, data = member
    file = {"file": ("first.txt", b"private evidence", "text/plain")}
    saved = await client.post(path + "/files", files=file, headers=headers)
    assert saved.status_code == 201
    with SessionLocal() as db:
        participant = db.get(Participant, data["participant_id"])
        if change == "rejected":
            db.get(Project, data["project_id"]).status = "rejected"
        elif change == "waiting":
            participant.is_waiting = True
        else:
            participant.status = "disabled"
        db.commit()
    expected = 409 if change == "rejected" else 403
    attachment = path + "/files/" + saved.json()["id"]
    assert (await client.delete(attachment, headers=headers)).status_code == expected
    assert (await client.post(path + "/files", files=file, headers=headers)).status_code == expected
    for update in ({"title": "Late change"}, {"status": "final"}, {"status": "withdrawn"}):
        assert (await client.patch(path, headers=headers, json=update)).status_code == expected
    current = (await client.get(path, headers=headers)).json()
    assert current["status"] == "draft" and current["title"] == data["title"]
    assert (await client.get(attachment, headers=headers)).content == b"private evidence"


async def test_disabling_agents_applies_to_saving_and_sealing_an_existing_draft(client):
    from tests.test_agents import _new_agent

    _, key = await _new_agent(client, _make_user())
    headers = {"X-API-Key": key}
    draft = await client.post("/api/agent/submissions", headers=headers, json={"title": "Preview"})
    assert draft.status_code == 201
    path = "/api/submissions/" + draft.json()["id"]
    _reset_event("OPEN", '{"agent_policy":"forbidden"}')
    assert (await client.patch(path, headers=headers, json={"title": "Edit"})).status_code == 403
    assert (await client.patch(path, headers=headers, json={"status": "final"})).status_code == 403


async def test_seal_scores_current_text_and_excludes_drafts_from_standings(client, member):
    headers, body = member
    path = await offer(client, member)
    board = (await client.get("/api/leaderboard")).json()["entries"]
    assert body["participant_id"] not in {e["participant"]["id"] for e in board}
    changed = await client.patch(path, headers=headers, json={"description": "Our result"})
    assert changed.status_code == 200
    sealed = await client.patch(path, headers=headers, json={"status": "final"})
    assert sealed.status_code == 200
    assert (await client.get(path + "/score", headers=headers)).json()["score_value"] == 30
    board = (await client.get("/api/leaderboard")).json()["entries"]
    winner = next(e for e in board if e["participant"]["id"] == body["participant_id"])
    assert winner["score"] == 30 and winner["project"]["id"] == body["project_id"]


async def test_draft_verdict_is_discarded_if_scoring_was_disabled_before_hand_in(client, member):
    headers, body = member
    path = await offer(client, member)
    assert (await client.get(path + "/score", headers=headers)).json()["score_value"] == 10
    _reset_event("OPEN", '{"auto_score": false}')
    sealed = await client.patch(
        path, headers=headers, json={"description": "Rewritten work", "status": "final"}
    )
    assert sealed.status_code == 200
    assert (await client.get(path + "/score")).status_code == 404
    board = (await client.get("/api/leaderboard")).json()["entries"]
    assert body["participant_id"] not in {row["participant"]["id"] for row in board}


@pytest.mark.parametrize("state", ["FINAL", "ARCHIVED"])
async def test_locked_scores_reject_all_write_paths(client, keeper, member, state):
    path = await offer(client, member)
    assert (await client.patch(path, headers=member[0], json={"status": "final"})).is_success
    score = (await client.get(path + "/score", headers=keeper)).json()
    _reset_event(state)
    admin_path = path.replace("/api/", "/api/admin/")
    sid = score["id"]
    operations = [
        ("POST", path + "/scores", {"score_value": 65}),
        ("POST", admin_path + "/rescore", None),
        ("PATCH", admin_path + "/status", {"status": "withdrawn"}),
        ("PATCH", f"/api/admin/scores/{sid}", {"score_value": 12, "reason": "late correction"}),
        ("DELETE", f"/api/scores/{sid}", None),
        ("POST", "/api/admin/scoring/rescore-all", None),
    ]
    for method, url, payload in operations:
        response = await client.request(method, url, headers=keeper, json=payload)
        assert response.status_code == 409, (method, url)
    assert (await client.get(path + "/score", headers=keeper)).json() == score


async def test_pending_scoring_blocks_final_but_unrelated_jobs_do_not(client, keeper, member):
    from app.database import SessionLocal
    from app.models.task import Task
    from app.services.worker import default_handlers, process_task

    path = await offer(client, member)
    assert (await client.patch(path, headers=member[0], json={"status": "final"})).is_success
    _reset_event("FROZEN")
    route = "/api/admin/event/state"
    with SessionLocal() as db:
        task = Task(type="score_submission", ref_id=path.split("/")[-1], status="running")
        unrelated = Task(type="export_bundle", status="queued")
        db.add_all([task, unrelated])
        db.commit()
        blocked = await client.post(route, headers=keeper, json={"state": "FINAL"})
        assert blocked.status_code == 409
        await process_task(db, task, default_handlers())
        assert task.status == "done"
        assert (await client.post(route, headers=keeper, json={"state": "FINAL"})).is_success
        before = (await client.get(path + "/score", headers=keeper)).json()
        late = Task(type="score_submission", ref_id=task.ref_id, status="running")
        db.add(late)
        db.commit()
        await process_task(db, late, default_handlers())
        assert (await client.get(path + "/score", headers=keeper)).json() == before
        db.delete(unrelated)
        db.commit()


async def test_agent_retry_scores_only_one_version(client):
    from tests.test_agents import _new_agent

    _, key = await _new_agent(client, _make_user())
    headers = {"X-API-Key": key, "Idempotency-Key": str(uuid4())}
    body = {"title": "First attempt", "payload": {"answer": 42}}
    first = await client.post("/api/agent/submissions", headers=headers, json=body)
    second = await client.post("/api/agent/submissions", headers=headers, json=body)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    path = "/api/submissions/" + first.json()["id"]
    response = await client.patch(path, headers=headers, json={"status": "final"})
    assert response.status_code == 200
    status = await client.get("/api/agent/submissions/" + first.json()["id"], headers=headers)
    assert status.json()["score"] == 50
