"""A live keeper roster, capacity and fair changes on the day."""

import asyncio

import pytest

from tests.event_site import isolated_event


@pytest.fixture
async def site(tmp_path):
    async with isolated_event(tmp_path) as event:
        yield event


async def test_last_place_is_atomic_and_restored_people_join_the_back(site):
    await site.configure(event_capacity=1)
    ids = [await site.petition("First"), await site.petition("Second")]
    credentials = await asyncio.gather(*(site.approve(aid) for aid in ids))
    roster = await site.roster()
    assert roster["totals"] == {"confirmed": 1, "waiting": 1, "teams": 0, "agents": 0}
    confirmed, waiting = sorted(roster["entries"], key=lambda p: p["is_waiting"])
    assert all(p["members"][0]["application_status"] == "approved" for p in (confirmed, waiting))
    waiting_headers = credentials[ids.index(waiting["members"][0]["application_id"])]
    cannot_join = await site.client.post(
        "/api/teams", headers=waiting_headers, json={"display_name": "Not yet"}
    )
    assert cannot_join.status_code == 409
    await site.admit("Third")
    change = f"/api/admin/roster/{confirmed['id']}"
    for action in ("drop", "reinstate"):
        res = await site.client.patch(
            change, headers=site.admin, json={"action": action, "reason": "Attendance changed"}
        )
        assert res.status_code == 200
    people = (await site.roster())["entries"]
    assert {p["id"] for p in people if not p["is_waiting"]} == {waiting["id"]}
    await site.configure(event_capacity=2)
    people = (await site.roster())["entries"]
    assert {p["id"] for p in people if p["is_waiting"]} == {confirmed["id"]}
    smaller = await site.client.patch(
        "/api/admin/event/config", headers=site.admin, json={"event_capacity": 1}
    )
    assert smaller.status_code == 409
    await site.configure(event_capacity=0)
    assert (await site.roster())["totals"]["confirmed"] == 3


async def test_team_last_seat_transfer_and_atomic_move(site):
    await site.configure(team_capacity=2)
    people = [await site.admit(name) for name in ("Ada", "Ben", "Cat", "Dee")]
    teams = []
    for i in range(2):
        team = await site.client.post(
            "/api/teams", json={"display_name": f"Crew {i}"}, headers=people[i]
        )
        assert team.status_code == 201
        teams.append(team.json())
    join = "/api/teams/join?invite_code=" + teams[0]["invite_code"]
    results = await asyncio.gather(*(site.client.post(join, headers=h) for h in people[2:]))
    assert sorted(r.status_code for r in results) == [200, 409]
    roster = await site.roster()
    crew = next(e for e in roster["entries"] if e["id"] == teams[0]["id"])
    captain, member = sorted(crew["members"], key=lambda m: m["role_in_team"])
    assert captain["role_in_team"] == "captain"
    assert member["email"] and member["application_id"]
    move = {"member_id": captain["member_id"], "team_id": teams[1]["id"], "reason": "Shift agreed"}
    blocked = await site.client.post("/api/admin/roster/move", headers=site.admin, json=move)
    assert blocked.status_code == 409
    handoff = await site.client.post(
        f"/api/teams/{crew['id']}/captain",
        headers=site.admin,
        json={"member_id": member["member_id"]},
    )
    assert handoff.status_code == 200
    moved = await site.client.post("/api/admin/roster/move", headers=site.admin, json=move)
    assert moved.status_code == 200
    entries = {entry["id"]: entry for entry in (await site.roster())["entries"]}
    assert len(entries[teams[0]["id"]]["members"]) == 1
    assert len(entries[teams[1]["id"]]["members"]) == 2
    assert all(
        sum(m["role_in_team"] == "captain" for m in entries[team["id"]]["members"]) == 1
        for team in teams
    )
    assert (await site.client.get("/api/admin/roster", headers=people[0])).status_code == 403


async def test_complete_roster_and_team_hand_in_status(site):
    from app.config import settings
    from app.models.participant import Participant

    with site.db() as db:
        db.add_all(
            Participant(event_id=settings.event_id, type="human", display_name=f"Person {i}")
            for i in range(101)
        )
        db.commit()
    owner = await site.admit("Leader")
    team = (
        await site.client.post("/api/teams", headers=owner, json={"display_name": "Crew"})
    ).json()
    proposal = await site.client.post(
        "/api/projects",
        headers=owner,
        json={
            "title": "Night train",
            "description": "Late service",
            "proposed_by_participant_id": team["id"],
        },
    )
    sub = await site.client.post(
        "/api/submissions",
        headers=owner,
        json={
            "title": "Draft",
            "project_id": proposal.json()["id"],
            "participant_id": team["id"],
        },
    )
    first = await site.roster()
    assert first["totals"]["confirmed"] == 102
    assert first["totals"]["teams"] == 1
    assert "Person 100" in {p["display_name"] for p in first["entries"]}
    crew = next(p for p in first["entries"] if p["id"] == team["id"])
    assert (crew["final_count"], crew["draft_count"]) == (0, 1)
    sealed = await site.client.patch(
        "/api/submissions/" + sub.json()["id"], headers=owner, json={"status": "final"}
    )
    assert sealed.status_code == 200
    crew = next(p for p in (await site.roster())["entries"] if p["id"] == team["id"])
    assert (crew["final_count"], crew["draft_count"]) == (1, 0)
    assert "invite_code" not in crew


async def test_import_never_puts_waiting_people_or_extra_members_on_a_team(site):
    await site.configure(team_capacity=1, event_capacity=2)
    data = b"name,email,team\nOne,one@example.com,Jazz\nTwo,two@example.com,Jazz\nThree,three@example.com,Soul\n"
    response = await site.client.post(
        "/api/admin/users/import-csv",
        headers=site.admin,
        files={"file": ("sample.csv", data, "text/csv")},
    )
    assert response.is_success, response.text
    created = response.json()["created"]
    assert [entry["is_waiting"] for entry in created] == [False, False, True]
    assert [entry["team"] for entry in created] == ["Jazz", None, None]
    assert "full" in created[1]["team_note"].lower()
    assert "waiting" in created[2]["team_note"].lower()
    roster = await site.roster()
    assert roster["totals"]["teams"] == 1
    team = next(p for p in roster["entries"] if p["type"] == "team")
    assert len(team["members"]) == 1
    assert roster["totals"]["waiting"] == 1


async def test_waiting_cannot_skip_admission_or_replace_a_disabled_profile(site):
    await site.configure(event_capacity=1)
    confirmed = await site.admit("First")
    waiting = await site.admit("Second")
    made = await site.client.post("/api/teams", headers=confirmed, json={"display_name": "Seats"})
    assert made.status_code == 201
    team = made.json()
    assert (
        await site.client.post(
            f"/api/teams/join?invite_code={team['invite_code']}",
            headers=waiting,
        )
    ).status_code == 409
    profile = (await site.client.get("/api/auth/me", headers=confirmed)).json()["participant"]
    drop = await site.client.patch(
        f"/api/admin/participants/{profile['id']}/status",
        headers=site.admin,
        json={"status": "disabled"},
    )
    assert drop.status_code == 200
    roster = await site.roster()
    assert roster["totals"] == {"confirmed": 1, "waiting": 0, "teams": 0, "agents": 0}
    retry = await site.client.post(
        "/api/participants",
        headers=confirmed,
        json={"display_name": "New profile"},
    )
    assert retry.status_code in (400, 409)
    assert (
        await site.client.post(
            "/api/participants",
            headers=waiting,
            json={"display_name": "Fake", "type": "team"},
        )
    ).status_code in (400, 422)


async def test_keeper_login_does_not_take_the_last_attendee_seat(site):
    from app.models.user import User
    from app.services.passwords import access_key_verifier

    await site.configure(event_capacity=1)
    with site.db() as db:
        keeper = db.query(User).filter_by(role="admin").one()
        keeper.access_key_verifier = access_key_verifier("keeper-test-key")
        db.commit()
    login = await site.client.post("/api/auth/login", json={"password": "keeper-test-key"})
    assert login.status_code == 200
    assert (await site.client.get("/api/auth/me")).json()["participants"] == []
    await site.admit("First")
    assert (await site.roster())["totals"] == {
        "confirmed": 1,
        "waiting": 0,
        "teams": 0,
        "agents": 0,
    }
