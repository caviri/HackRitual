"""The keeper can edit tomorrow's form without changing yesterday's answers."""

from __future__ import annotations

from uuid import uuid4

import pytest

from tests.test_event import _headers, _make_user, _reset_event

PUBLIC = "/api/applications"
ADMIN = "/api/admin/applications"
QUESTIONS = [
    {"id": "subject", "type": "short_text", "label": "What draws you here?", "required": True},
    {"id": "notes", "type": "long_text", "label": "What do you need?"},
    {"id": "hours", "type": "number", "label": "Hours available"},
    {"id": "mentor", "type": "boolean", "label": "Mentor others?", "required": True},
    {"id": "track", "type": "single_choice", "label": "Track", "options": ["A", "B"]},
    {"id": "days", "type": "multiple_choice", "label": "Days", "options": ["Sat", "Sun"]},
]
ANSWERS = {
    "subject": "New tools",
    "notes": "Power at the desk",
    "hours": 0,
    "mentor": False,
    "track": "B",
    "days": ["Sun", "Sat"],
}


@pytest.fixture
def keeper():
    _reset_event("OPEN")
    yield _headers(_make_user("admin"))
    from app.database import SessionLocal
    from app.models.application import ApplicationForm

    with SessionLocal() as db:
        db.query(ApplicationForm).delete()
        db.commit()
    _reset_event("OPEN")


def _person(**extra):
    return {"name": "Rae Vale", "email": f"{uuid4()}@example.test", **extra}


async def _configure(client, keeper):
    response = await client.put(f"{ADMIN}/questions", headers=keeper, json={"questions": QUESTIONS})
    assert response.status_code == 200, response.text
    current = await client.get(f"{PUBLIC}/questions")
    assert current.json() == response.json()
    return current.json()


@pytest.mark.parametrize("profile,portrait", [(True, False), (False, True)])
async def test_short_form_and_independent_publication_choices(client, keeper, profile, portrait):
    from app.database import SessionLocal
    from app.models.user import User

    assert (await client.get(f"{PUBLIC}/questions")).json() == []
    for preferences in ({}, {"publish_profile": profile, "publish_portrait": portrait}):
        response = await client.post(PUBLIC, json=_person(**preferences))
        assert response.status_code == 201
        assert set(response.json()) == {"id", "status"}
        approved = await client.post(f"{ADMIN}/{response.json()['id']}/approve", headers=keeper)
        assert approved.status_code == 200
        with SessionLocal() as db:
            user = db.get(User, approved.json()["user_id"])
            assert user.publish_profile is preferences.get("publish_profile", False)
            assert user.publish_portrait is preferences.get("publish_portrait", False)


async def test_review_export_and_replay_use_the_original_form(client, keeper):
    questions = await _configure(client, keeper)
    body = _person(
        skills=[" Rust ", "Design"],
        ranked_project_interests=["Owls", "Fern"],
        answers=ANSWERS,
        presented_questions=questions,
        publish_profile=True,
    )
    key = {"Idempotency-Key": str(uuid4())}
    response = await client.post(PUBLIC, headers=key, json=body)
    assert response.status_code == 201
    app_id = response.json()["id"]

    replacement = [{**QUESTIONS[0], "label": "A different question"}]
    changed = await client.put(
        f"{ADMIN}/questions", headers=keeper, json={"questions": replacement}
    )
    assert changed.status_code == 200
    repeated = await client.post(PUBLIC, headers=key, json=body)
    assert repeated.json() == response.json()
    stale = await client.post(PUBLIC, json={**body, **_person()})
    assert stale.status_code == 409
    assert "questions" in stale.json()["detail"].lower()
    approved = await client.post(f"{ADMIN}/{app_id}/approve", headers=keeper)
    assert approved.status_code == 200
    password = approved.json()["user"]["access_password"]

    for url in (ADMIN, f"{ADMIN}/export"):
        review = await client.get(url, headers=keeper)
        assert review.status_code == 200
        assert password not in review.text
        assert "access_key_verifier" not in review.text
        row = next(a for a in review.json()["applications"] if a["id"] == app_id)
        assert row["question_snapshot"] == questions
        assert row["answers"] == ANSWERS
        assert row["skills"] == ["Rust", "Design"]
        assert row["ranked_project_interests"] == ["Owls", "Fern"]
        assert row["publish_profile"] is True
        assert row["publish_portrait"] is False
        if url.endswith("/export"):
            assert "attachment" in review.headers["content-disposition"]
            assert "no-store" in review.headers["cache-control"]


async def test_wrong_answer_types_never_create_a_record(client, keeper):
    from app.database import SessionLocal
    from app.models.application import Application

    await _configure(client, keeper)
    person = _person()
    for invalid in (
        {},
        {**ANSWERS, "subject": "  "},
        {**ANSWERS, "unasked": 3},
        {**ANSWERS, "mentor": "false"},
        {**ANSWERS, "mentor": 1},
        {**ANSWERS, "hours": True},
        {**ANSWERS, "hours": "2"},
        {**ANSWERS, "track": "C"},
        {**ANSWERS, "days": ["Sat", "Fri"]},
        {**ANSWERS, "days": ["Sun", "Sun"]},
        {**ANSWERS, "days": "Sat"},
    ):
        result = await client.post(PUBLIC, json={**person, "answers": invalid})
        assert result.status_code == 422, invalid
    with SessionLocal() as db:
        assert db.query(Application).filter_by(email=person["email"]).count() == 0


async def test_invalid_configuration_and_preferences_are_rejected(client, keeper):
    for invalid in (
        [QUESTIONS[0], QUESTIONS[0]],
        [{**QUESTIONS[0], "label": " "}],
        [{**QUESTIONS[0], "type": "html"}],
        [{**QUESTIONS[4], "options": ["a", " A "]}],
        [{**QUESTIONS[0], "options": ["a", "b"]}],
        [{**QUESTIONS[4], "options": ["a"]}],
        [{**QUESTIONS[0], "id": "__proto__"}],
        [{**QUESTIONS[0], "id": f"q{i}"} for i in range(21)],
    ):
        r = await client.put(f"{ADMIN}/questions", headers=keeper, json={"questions": invalid})
        assert r.status_code == 422, invalid
    for invalid in (
        {"skills": ["Rust", " rust "]},
        {"ranked_project_interests": ["Moss", "Moss"]},
        {"publish_profile": "true"},
        {"answers": {"unknown": "anything"}},
    ):
        result = await client.post(PUBLIC, json=_person(**invalid))
        assert result.status_code == 422


async def test_only_keepers_may_edit_or_export_and_the_seal_preserves_the_form(client, keeper):
    ordinary = _headers(_make_user("user"))
    for headers, expected in (({}, 401), (ordinary, 403)):
        result = await client.put(f"{ADMIN}/questions", headers=headers, json={"questions": []})
        assert result.status_code == expected
        assert (await client.get(f"{ADMIN}/export", headers=headers)).status_code == expected
    current = await _configure(client, keeper)
    _reset_event("FROZEN")
    result = await client.put(f"{ADMIN}/questions", headers=keeper, json={"questions": []})
    assert result.status_code == 409
    assert (await client.get(f"{PUBLIC}/questions")).json() == current
