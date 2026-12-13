"""Optional awards use separate ballots and never change automatic scoring."""

import asyncio

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.orm import Session


@pytest.fixture
async def awards(tmp_path):
    from app.config import settings
    from app.database import Base, _make_engine, get_db
    from app.main import create_app
    from app.models.event import Event
    from app.models.participant import Participant
    from app.models.participant_member import ParticipantMember
    from app.models.project import Project
    from app.models.score import Score
    from app.models.submission import Submission
    from app.models.user import User
    from app.services.auth import create_jwt

    engine = _make_engine(str(tmp_path / "awards.db"))
    Base.metadata.create_all(engine)
    headers = {}
    event = settings.event_id
    with Session(engine) as db:
        db.add(
            Event(
                id=event,
                title="Awards",
                state="FROZEN",
                start_at=settings.event_start,
                end_at=settings.event_end,
            )
        )
        for uid in ("keeper", "jury", "other", "audience", "member", "waiting", "visitor"):
            role = {"keeper": "admin", "jury": "judge", "other": "judge"}.get(uid, "user")
            user = User(id=uid, email=f"{uid}@private.test", role=role)
            db.add(user)
            db.flush()
            headers[uid] = {"Authorization": f"Bearer {create_jwt(user)}"}
        for pid in ("alpha", "beta", "crowd", "wait", "rejected"):
            db.add(
                Participant(
                    id=pid,
                    event_id=event,
                    type="team" if pid == "alpha" else "human",
                    is_waiting=pid == "wait",
                    display_name="Team A" if pid == "alpha" else f"Confidential {pid}",
                )
            )
        db.flush()
        for uid, pid in (
            ("member", "alpha"),
            ("member", "crowd"),
            ("audience", "crowd"),
            ("waiting", "wait"),
        ):
            db.add(ParticipantMember(user_id=uid, participant_id=pid, role_in_team="member"))
        for pid in ("alpha", "beta", "rejected"):
            db.add(
                Project(
                    id=f"p-{pid}",
                    event_id=event,
                    proposed_by_participant_id=pid,
                    title=f"Project {pid}",
                    description="Confidential project notes",
                    status="rejected" if pid == "rejected" else "approved",
                )
            )
        db.flush()
        for sid, pid, version, status in (
            ("old", "alpha", 1, "final"),
            ("a", "alpha", 2, "final"),
            ("draft", "alpha", 3, "draft"),
            ("b", "beta", 1, "final"),
            ("bad", "rejected", 1, "final"),
        ):
            db.add(
                Submission(
                    id=sid,
                    event_id=event,
                    project_id=f"p-{pid}",
                    participant_id=pid,
                    version=version,
                    status=status,
                    result="Confidential answer",
                )
            )
        db.flush()
        db.add(Score(submission_id="a", score_value=82.5, status="scored"))
        db.commit()

    def get_test_db():
        with Session(engine) as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = get_test_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, headers, engine
    finally:
        engine.dispose()


API = "/api/awards"
ADMIN = "/api/admin/awards"
AUDIENCE = {
    "title": "Audience choice",
    "criteria": "Pick the most useful contribution.",
    "electorate": "audience",
}
JURY = {
    "title": "Craft",
    "criteria": "Care and precision.",
    "electorate": "jury",
    "judge_ids": ["jury"],
}


async def _open(client, headers, body):
    draft = await client.post(ADMIN, json=body, headers=headers["keeper"])
    assert draft.status_code == 201, draft.text
    award = draft.json()["id"]
    opened = await client.post(f"{ADMIN}/{award}/open", headers=headers["keeper"])
    assert opened.status_code == 200 and opened.json()["state"] == "open", opened.text
    return award


def _vote(client, headers, award, uid, sid):
    return client.post(f"{API}/{award}/votes", headers=headers[uid], json={"submission_id": sid})


async def test_default_disabled_and_admin_only_setup(awards):
    client, headers, _ = awards
    public = await client.get(API)
    assert public.status_code == 200
    assert public.json() == {"enabled": False, "categories": []}
    assert (await client.get(f"{API}/ballot")).status_code == 401
    assert (await _vote(client, headers, "disabled", "audience", "a")).status_code == 404
    assert (await client.get(ADMIN, headers=headers["jury"])).status_code == 403
    assert (await client.post(ADMIN, headers=headers["audience"], json=AUDIENCE)).status_code == 403
    for bad in (
        {**JURY, "judge_ids": []},
        {**JURY, "judge_ids": ["unknown"]},
        {**AUDIENCE, "judge_ids": ["jury"]},
        {**AUDIENCE, "title": "   "},
    ):
        assert (await client.post(ADMIN, json=bad, headers=headers["keeper"])).status_code == 422
    draft = await client.post(ADMIN, json=JURY, headers=headers["keeper"])
    assert draft.status_code == 201, draft.text
    award = draft.json()["id"]
    assert (await client.get(API)).json()["enabled"] is False
    assert (await _vote(client, headers, award, "jury", "a")).status_code == 409
    updated = await client.put(f"{ADMIN}/{award}", json=AUDIENCE, headers=headers["keeper"])
    assert updated.json()["electorate"] == "audience"


async def test_limited_jury_and_confirmed_audience_ballots(awards):
    client, headers, _ = awards
    jury = await _open(client, headers, JURY)
    audience = await _open(client, headers, AUDIENCE)
    for uid in ("other", "visitor", "waiting", "keeper"):
        assert (await client.get(API + "/ballot", headers=headers[uid])).json() == []
        assert (await _vote(client, headers, jury, uid, "a")).status_code == 403
        assert (await _vote(client, headers, audience, uid, "a")).status_code == 403
    for uid, expected in (("jury", jury), ("audience", audience), ("member", audience)):
        ballot = await client.get(API + "/ballot", headers=headers[uid])
        [category] = ballot.json()
        assert category["id"] == expected
        choices = {choice["submission_id"] for choice in category["choices"]}
        assert choices == ({"b"} if uid == "member" else {"a", "b"})
        assert "@private.test" not in ballot.text and "Confidential" not in ballot.text
    assert (await _vote(client, headers, audience, "member", "a")).status_code == 403
    for ineligible in ("old", "draft", "bad"):
        assert (await _vote(client, headers, jury, "jury", ineligible)).status_code == 404
    vote = await _vote(client, headers, jury, "jury", "b")
    assert vote.status_code == 201, vote.text
    assert (await _vote(client, headers, jury, "jury", "a")).status_code == 409
    [ballot] = (await client.get(API + "/ballot", headers=headers["jury"])).json()
    assert ballot["voted_for"] == "b"
    assert (await client.post(f"{ADMIN}/{jury}/close", headers=headers["jury"])).status_code == 403


async def test_duplicate_vote_race_and_frozen_tie_publication(awards):
    from app.models.audit_log import AuditLog
    from app.models.award import AwardVote
    from app.models.score import Score

    client, headers, engine = awards
    keeper = headers["keeper"]
    category = await _open(client, headers, AUDIENCE)
    path = f"{ADMIN}/{category}"
    assert (await client.put(path, json=JURY, headers=keeper)).status_code == 409
    assert (await client.post(path + "/publish", headers=keeper)).status_code == 409
    attempts = await asyncio.gather(
        *[_vote(client, headers, category, "audience", "a") for _ in range(2)]
    )
    assert sorted(r.status_code for r in attempts) == [201, 409]
    assert (await _vote(client, headers, category, "member", "b")).status_code == 201
    closed = await client.post(path + "/close", headers=keeper)
    assert closed.json()["vote_count"] == 2
    assert len(closed.json()["winners"]) == 2
    assert (await _vote(client, headers, category, "member", "b")).status_code == 409
    assert (await client.post(path + "/open", headers=keeper)).status_code == 409
    public = await client.get(API)
    assert public.json()["categories"][0]["winners"] == []
    assert "Project alpha" not in public.text
    assert (await client.post(path + "/publish", headers=keeper)).status_code == 200
    result = await client.get(API)
    [published] = result.json()["categories"]
    assert {w["submission_id"] for w in published["winners"]} == {"a", "b"}
    for private in ("@private.test", "Confidential", "judge_ids", "voter_id", "vote_count"):
        assert private not in result.text
    with Session(engine) as db:
        assert db.query(AwardVote).count() == 2
        assert db.query(Score).one().score_value == 82.5
        assert db.query(AuditLog).filter_by(action="award.vote").count() == 2


async def test_showcase_discloses_only_published_winners(awards):
    client, headers, _ = awards
    category = await _open(client, headers, JURY)
    assert (await _vote(client, headers, category, "jury", "b")).status_code == 201
    path = f"{ADMIN}/{category}"
    assert (await client.post(path + "/close", headers=headers["keeper"])).status_code == 200
    closed = await client.get("/api/export/showcase.json")
    assert closed.json()["awards"] == []
    assert JURY["title"] not in (await client.get("/api/export/showcase.html")).text
    assert (await client.post(path + "/publish", headers=headers["keeper"])).status_code == 200
    exported = await client.get("/api/export/showcase.json")
    [award] = exported.json()["awards"]
    assert award["title"] == JURY["title"]
    assert [w["title"] for w in award["winners"]] == ["Project beta"]
    saved = await client.get("/api/export/showcase.html?dl=1")
    html = saved.text.split("<script")[0]
    assert JURY["title"] in html
    for private in ("@private.test", "judge_ids", "voter_id", "vote_count"):
        assert private not in saved.text and private not in exported.text


async def test_published_winner_observes_current_consent_and_eligibility(awards):
    from app.models.participant import Participant
    from app.models.participant_member import ParticipantMember
    from app.models.user import User

    client, headers, engine = awards
    with Session(engine) as db:
        db.add(ParticipantMember(user_id="visitor", participant_id="beta", role_in_team="captain"))
        db.get(User, "visitor").publish_profile = True
        db.commit()
    award = await _open(client, headers, JURY)
    assert (await _vote(client, headers, award, "jury", "b")).status_code == 201
    for step in ("close", "publish"):
        response = await client.post(f"{ADMIN}/{award}/{step}", headers=headers["keeper"])
        assert response.status_code == 200, response.text
    result = await client.get(API)
    assert "Confidential beta" in result.text and "@private.test" not in result.text
    with Session(engine) as db:
        db.get(User, "visitor").publish_profile = False
        db.commit()
    result = await client.get(API)
    assert "Confidential" not in result.text and "Participant " in result.text
    with Session(engine) as db:
        db.get(Participant, "beta").status = "disabled"
        db.commit()
    assert (await client.get(API)).json()["categories"][0]["winners"] == []


async def test_voting_window_and_late_form(awards):
    from app.config import settings
    from app.models.event import Event

    client, headers, engine = awards
    keeper = headers["keeper"]

    def set_state(state):
        with Session(engine) as db:
            db.get(Event, settings.event_id).state = state
            db.commit()

    set_state("OPEN")
    created = await client.post(ADMIN, json=AUDIENCE, headers=keeper)
    category = created.json()["id"]
    path = f"{ADMIN}/{category}"
    assert (await client.post(path + "/open", headers=keeper)).status_code == 409
    set_state("FROZEN")
    assert (await client.post(path + "/open", headers=keeper)).status_code == 200
    assert (await client.get(API + "/ballot", headers=headers["audience"])).json()
    set_state("FINAL")
    assert (await client.get(API + "/ballot", headers=headers["audience"])).json() == []
    assert (await _vote(client, headers, category, "audience", "a")).status_code == 409
    assert (await client.post(path + "/close", headers=keeper)).status_code == 200
    assert (await client.post(path + "/publish", headers=keeper)).status_code == 409
    set_state("ARCHIVED")
    assert (await client.post(ADMIN, json=JURY, headers=keeper)).status_code == 409
