"""Repository-link authorization — only the project's people may modify."""

from __future__ import annotations

import uuid
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest

from tests.test_event import _reset_event


@pytest.fixture(autouse=True)
def open_project_links():
    _reset_event("OPEN")
    yield
    _reset_event("OPEN")


def _make_user(role: str = "user"):
    from app.database import SessionLocal
    from app.models.user import User
    from app.services.auth import create_jwt

    with SessionLocal() as db:
        user = User(email=f"{role}_{uuid.uuid4()}@test.local", role=role)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user.id, create_jwt(user)


def _make_project_with_owner(owner_user_id: str):
    from app.config import settings
    from app.database import SessionLocal
    from app.models.participant import Participant
    from app.models.participant_member import ParticipantMember
    from app.models.project import Project

    with SessionLocal() as db:
        participant = Participant(
            event_id=settings.event_id,
            type="human",
            display_name=f"owner_{uuid.uuid4().hex[:6]}",
            status="active",
        )
        db.add(participant)
        db.flush()
        db.add(
            ParticipantMember(
                participant_id=participant.id,
                user_id=owner_user_id,
                role_in_team="captain",
            )
        )
        project = Project(
            event_id=settings.event_id,
            proposed_by_participant_id=participant.id,
            title=f"repo-guard-{uuid.uuid4().hex[:6]}",
            description="x",
            status="approved",
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        return project.id


_REPO_URL = "https://github.com/example/garden"


@pytest.mark.anyio
async def test_stranger_cannot_attach_repo(client):
    owner_id, _ = _make_user()
    project_id = _make_project_with_owner(owner_id)
    _, stranger_token = _make_user()

    resp = await client.post(
        f"/api/projects/{project_id}/repos",
        json={"url": _REPO_URL},
        cookies={"session": stranger_token},
    )
    assert resp.status_code == 403


@pytest.mark.anyio
async def test_member_can_attach_and_detach(client):
    owner_id, owner_token = _make_user()
    project_id = _make_project_with_owner(owner_id)

    with patch("app.routers.repos.repo_service.fetch_github", new=AsyncMock()):
        created = await client.post(
            f"/api/projects/{project_id}/repos",
            json={"url": _REPO_URL},
            cookies={"session": owner_token},
        )
    assert created.status_code == 201, created.text
    repo_id = created.json()["id"]

    _, stranger_token = _make_user()
    forbidden = await client.delete(
        f"/api/projects/{project_id}/repos/{repo_id}",
        cookies={"session": stranger_token},
    )
    assert forbidden.status_code == 403

    gone = await client.delete(
        f"/api/projects/{project_id}/repos/{repo_id}",
        cookies={"session": owner_token},
    )
    assert gone.status_code == 204


@pytest.mark.anyio
async def test_admin_can_attach_anywhere(client):
    owner_id, _ = _make_user()
    project_id = _make_project_with_owner(owner_id)
    _, admin_token = _make_user(role="admin")

    with patch("app.routers.repos.repo_service.fetch_github", new=AsyncMock()):
        resp = await client.post(
            f"/api/projects/{project_id}/repos",
            json={"url": "https://github.com/example/keeper-repo"},
            cookies={"session": admin_token},
        )
    assert resp.status_code == 201


@pytest.mark.anyio
async def test_anonymous_cannot_attach(client):
    owner_id, _ = _make_user()
    project_id = _make_project_with_owner(owner_id)
    resp = await client.post(
        f"/api/projects/{project_id}/repos", json={"url": _REPO_URL}
    )
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_repo_list_reports_can_edit(client):
    owner_id, owner_token = _make_user()
    project_id = _make_project_with_owner(owner_id)
    _, stranger_token = _make_user()

    anon = await client.get(f"/api/projects/{project_id}/repos")
    assert anon.status_code == 200
    assert anon.json()["can_edit"] is False

    stranger = await client.get(
        f"/api/projects/{project_id}/repos", cookies={"session": stranger_token}
    )
    assert stranger.json()["can_edit"] is False

    owner = await client.get(
        f"/api/projects/{project_id}/repos", cookies={"session": owner_token}
    )
    assert owner.json()["can_edit"] is True
    assert owner.json()["repositories"] == []


async def test_public_activity_is_redacted_and_obeys_project_visibility(client):
    from app.database import SessionLocal
    from app.models.project import Project
    from app.models.repository import RepoCommit, Repository

    uid, token = _make_user()
    project_id = _make_project_with_owner(uid)
    owner = {"Authorization": f"Bearer {token}"}
    _, stranger = _make_user()
    marker = "withheld@example.com"
    with SessionLocal() as db:
        pid = db.get(Project, project_id).proposed_by_participant_id
        repo = Repository(
            project_id=project_id,
            url=_REPO_URL,
            host="github",
            owner="example",
            repo="garden",
            last_polled_at=datetime.utcnow(),
            polling_error=marker,
        )
        db.add(repo)
        db.flush()
        rid = repo.id
        db.add(
            RepoCommit(
                repository_id=rid,
                sha="1234567890",
                message=marker,
                author_name=marker,
                author_login=marker,
                author_profile_url=marker,
                author_avatar_url=marker,
                committed_at=datetime.utcnow(),
            )
        )
        db.commit()
    path = f"/api/projects/{project_id}/repos"
    feed = f"/api/feed/participant/{pid}"
    assert marker in (await client.get(path, headers=owner)).text
    for url in (path, feed):
        response = await client.get(url)
        assert response.status_code == 200
        assert "1234567" in response.text
        assert marker not in response.text
    with patch("app.routers.repos.repo_service.fetch_github", new=AsyncMock()) as fetch:
        refresh = f"{path}/{rid}/refresh"
        assert (
            await client.post(refresh, headers={"Authorization": f"Bearer {stranger}"})
        ).status_code == 403
        _reset_event("FROZEN")
        assert (await client.get(path, headers=owner)).json()["can_edit"] is False
        assert (await client.post(refresh, headers=owner)).status_code == 409
        assert (await client.delete(f"{path}/{rid}", headers=owner)).status_code == 409
        assert (
            await client.post(path, headers=owner, json={"url": _REPO_URL + "-2"})
        ).status_code == 409
        fetch.assert_not_called()
    with SessionLocal() as db:
        db.get(Project, project_id).status = "rejected"
        db.commit()
    assert (await client.get(path)).status_code == 404
    assert (await client.get(feed)).json() == []


async def test_nonpublic_repository_metadata_is_never_cached(client):
    from app.database import SessionLocal
    from app.models.repository import RepoCommit, Repository
    from app.services.repos import fetch_github

    uid, _ = _make_user()
    with SessionLocal() as db:
        repo = Repository(
            project_id=_make_project_with_owner(uid),
            url=_REPO_URL,
            host="github",
            owner="example",
            repo="garden",
            description="old cached description",
        )
        db.add(repo)
        db.flush()
        db.add(
            RepoCommit(
                repository_id=repo.id,
                sha="stale",
                message="past",
                author_name="author",
                committed_at=datetime.utcnow(),
            )
        )
        db.commit()
        with patch(
            "app.services.repos._gh_get",
            new=AsyncMock(
                return_value={
                    "private": True,
                    "description": "unpublished",
                }
            ),
        ) as fetch:
            await fetch_github(repo, db)
            fetch.assert_awaited_once()
        assert repo.description is None
        assert repo.polling_error
        assert db.query(RepoCommit).filter_by(repository_id=repo.id).count() == 0
