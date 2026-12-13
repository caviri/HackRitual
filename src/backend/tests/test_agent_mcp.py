"""Run the optional agent bridge over stdio against a disposable loopback event."""

import json
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import timedelta
from importlib.util import find_spec
from pathlib import Path
from uuid import uuid4

import pytest

from tests.event_site import live_event

pytestmark = pytest.mark.skipif(find_spec("mcp") is None, reason="requires --extra mcp")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "hackritual_mcp.py"


@asynccontextmanager
async def bridge(tmp_path, *, lose_draft_receipt=False):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async with live_event(tmp_path) as (site, origin):
        if lose_draft_receipt:
            from fastapi.responses import Response

            @site.app.middleware("http")
            async def drop_first_receipt(request, call_next):
                nonlocal lose_draft_receipt
                result = await call_next(request)
                if (
                    lose_draft_receipt
                    and request.url.path == "/api/submissions"
                    and result.status_code == 201
                ):
                    lose_draft_receipt = False
                    return Response(status_code=503)
                return result

        owner = await site.admit("Scout's owner")
        issued = await site.client.post("/api/agents", headers=owner, json={"name": "Scout"})
        assert issued.status_code == 201, issued.text
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(SCRIPT)],
            env={
                "HACKRITUAL_API_URL": origin,
                "HACKRITUAL_API_KEY": issued.json()["api_key"],
                "PYTHONUTF8": "1",
            },
        )
        async with stdio_client(params) as streams:
            async with ClientSession(
                *streams, read_timeout_seconds=timedelta(seconds=15)
            ) as session:
                await session.initialize()
                yield session, site, owner


async def _call(session, tool, **args):
    reply = await session.call_tool(tool, args)
    assert not reply.isError, reply.content
    return json.loads(reply.content[0].text)


async def test_mcp_proposal_and_draft_retry_preserve_version(tmp_path):
    async with bridge(tmp_path) as (session, _, _):
        identity = await _call(session, "whoami")
        proposal = {
            "title": "Weather gauge",
            "description": "A measurement",
            "proposed_by_participant_id": identity["participant_id"],
            "idempotency_key": uuid4().hex,
        }
        project = await _call(session, "propose_project", **proposal)
        assert (await _call(session, "propose_project", **proposal))["id"] == project["id"]
        values = {
            "project_id": project["id"],
            "participant_id": identity["participant_id"],
            "title": "First reading",
            "idempotency_key": uuid4().hex,
        }
        draft = await _call(session, "create_submission", **values)
        assert draft["status"] == "draft" and draft["version"] == 1
        assert (await _call(session, "create_submission", **values))["id"] == draft["id"]
        conflict = await session.call_tool("create_submission", {**values, "title": "Changed"})
        assert conflict.isError and "409" in conflict.content[0].text
        assert [s["id"] for s in await _call(session, "list_my_submissions")] == [draft["id"]]


async def test_mcp_solo_draft_and_withdrawal_are_separate(tmp_path):
    async with bridge(tmp_path) as (session, _, _):
        values = {"idempotency_key": uuid4().hex, "title": "Solo", "payload": {"value": 17}}
        draft = await _call(session, "create_agent_draft", **values)
        assert draft["status"] == "draft"
        assert (await _call(session, "create_agent_draft", **values))["id"] == draft["id"]
        saved = await _call(session, "get_submission", submission_id=draft["id"])
        assert json.loads(saved["payload_json"]) == {"value": 17}
        args = {"submission_id": draft["id"]}
        assert (await session.call_tool("withdraw_submission", args)).isError
        assert (await _call(session, "get_submission_status", **args))["status"] == "draft"
        assert (await _call(session, "withdraw_submission", **args, confirm=True))[
            "status"
        ] == "withdrawn"


async def test_mcp_api_failures_are_tool_errors(tmp_path):
    async with bridge(tmp_path) as (session, _, _):
        reply = await session.call_tool("get_project", {"project_id": uuid4().hex})
        assert reply.isError and "404" in reply.content[0].text


async def test_mcp_team_must_review_current_version_and_confirm_before_finalizing(tmp_path):
    async with bridge(tmp_path) as (session, site, owner):
        identity = await _call(session, "whoami")
        team = await site.client.post(
            "/api/teams", json={"display_name": "Forecast"}, headers=owner
        )
        assert team.status_code == 201, team.text
        team_id = team.json()["id"]
        link = await site.client.post(
            f"/api/teams/{team_id}/agents", json={"agent_id": identity["id"]}, headers=owner
        )
        assert link.status_code == 201, link.text
        assert team_id in [p["id"] for p in (await _call(session, "whoami"))["participants"]]
        project = await _call(
            session,
            "propose_project",
            proposed_by_participant_id=team_id,
            title="Forecast",
            description="Weekly",
            idempotency_key=uuid4().hex,
        )
        draft = await _call(
            session,
            "create_submission",
            participant_id=team_id,
            project_id=project["id"],
            title="Draft",
            idempotency_key=uuid4().hex,
        )
        args = {"submission_id": draft["id"]}
        await _call(session, "update_submission", **args, title="Revised")
        assert (await session.call_tool("update_submission", {**args, "status": "final"})).isError
        before = await _call(session, "review_submission", **args)
        assert before["submission"]["title"] == "Revised" and before["files"] == []
        seal = {**args, "expected_revision": before["revision"]}
        assert (await session.call_tool("finalize_submission", seal)).isError
        changed = await site.client.patch(
            f"/api/submissions/{draft['id']}", json={"description": "Human edit"}, headers=owner
        )
        assert changed.status_code == 200, changed.text
        conflict = await session.call_tool("finalize_submission", {**seal, "confirm": True})
        assert conflict.isError and "409" in conflict.content[0].text
        review = await _call(session, "review_submission", **args)
        assert review["submission"]["status"] == "draft"
        final = await _call(
            session,
            "finalize_submission",
            **args,
            expected_revision=review["revision"],
            confirm=True,
        )
        assert final["status"] == "final"
        status = await _call(session, "get_submission_status", **args)
        assert status["score"] == 30
        board = await _call(session, "get_leaderboard")
        assert [(row["participant"]["id"], row["score"]) for row in board["entries"]] == [
            (team_id, 30)
        ]


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("HACKRITUAL_API_URL", "http://example.invalid"),
        ("HACKRITUAL_API_URL", "https://name:secret@example.invalid"),
        ("HACKRITUAL_API_URL", "https://invalid host.example"),
        ("HACKRITUAL_API_URL", "https://example.invalid:0"),
        ("HACKRITUAL_API_KEY", "human-credential-1234"),
        ("HACKRITUAL_TIMEOUT", "not-a-delay"),
    ],
)
def test_mcp_refuses_invalid_connection_settings_without_echoing_them(setting, value):
    key = f"ak_{uuid4().hex}"
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    env["HACKRITUAL_API_KEY"] = key
    env[setting] = value
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=b"",
        env=env,
        capture_output=True,
        timeout=15,
    )
    assert proc.returncode != 0 and setting.encode() in proc.stderr
    assert key.encode() not in proc.stderr and value.encode() not in proc.stderr


async def test_mcp_legacy_create_recovers_a_lost_success_receipt(tmp_path):
    async with bridge(tmp_path, lose_draft_receipt=True) as (session, _, _):
        identity = await _call(session, "whoami")
        project = await _call(
            session,
            "propose_project",
            title="Gauge",
            description="Humidity",
            proposed_by_participant_id=identity["participant_id"],
        )
        draft = {"project_id": project["id"], "participant_id": identity["participant_id"]}
        lost = await session.call_tool("create_submission", draft)
        assert lost.isError and "503" in lost.content[0].text
        key = json.loads(lost.content[0].text)["idempotency_key"]
        replay = await _call(session, "create_submission", **draft, idempotency_key=key)
        assert replay["version"] == 1
        entries = await _call(session, "list_my_submissions")
        assert [s["id"] for s in entries] == [replay["id"]]
