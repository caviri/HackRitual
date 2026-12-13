"""Use the marketplace package in isolation, as Claude Code installs it."""

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest

from tests.event_site import live_event


@pytest.fixture
def plugin(tmp_path):
    root = Path(__file__).resolve().parents[3]
    market = json.loads((root / ".claude-plugin/marketplace.json").read_bytes())
    entry = next(p for p in market["plugins"] if p["name"] == "hackritual")
    install = shutil.copytree(root / entry["source"], tmp_path / "installed plugin")
    manifest = json.loads((install / ".claude-plugin/plugin.json").read_bytes())
    assert manifest["name"] == entry["name"]
    for name in ("participate", "submit", "manage", "export"):
        assert (install / "skills" / name / "SKILL.md").is_file()

    async def run(origin, *args, agent=None, keeper=None, fail=False):
        env = {k: v for k, v in os.environ.items() if not k.startswith("HACKRITUAL_")}
        env["HACKRITUAL_API_URL"] = origin
        if agent:
            env["HACKRITUAL_API_KEY"] = agent
        if keeper:
            env["HACKRITUAL_KEEPER_PASSWORD"] = keeper
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-X",
            "utf8",
            str(install / "scripts/hackritual.py"),
            *map(str, args),
            env=env,
            cwd=tmp_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(proc.communicate(), 20)
        for secret in (agent, keeper):
            if secret:
                assert secret.encode() not in out + err
        if fail:
            assert proc.returncode and not out and b"Traceback" not in err
            return err.decode()
        assert proc.returncode == 0, err.decode()
        return json.loads(out)

    return run


async def test_agent_can_participate_and_hand_in_the_reviewed_version(tmp_path, plugin):
    async with live_event(tmp_path) as (site, origin):
        owner = await site.admit("Iris")
        result = await site.client.post("/api/agents", headers=owner, json={"name": "Field notes"})
        key = result.json()["api_key"]
        assert (await plugin(origin, "event"))["actions"]["submit"]
        me = await plugin(origin, "whoami", agent=key)
        participant = me["participant_id"]
        assert participant != me["id"]
        assert "owner_user_id" not in me

        source = tmp_path / "work.json"
        source.write_text('{"title":"Rain map", "description":"Two stations"}')
        proposal = (
            "propose",
            "--participant",
            participant,
            "--input",
            source,
            "--request-id",
            uuid4().hex,
        )
        project = await plugin(origin, *proposal, agent=key)
        assert (await plugin(origin, *proposal, agent=key))["id"] == project["id"]
        assert project["id"] in {p["id"] for p in await plugin(origin, "projects")}
        source.write_text('{"title":"First run","result":"2","payload":{"secret":"unlisted"}}')
        draft = (
            "draft",
            "--participant",
            participant,
            "--project",
            project["id"],
            "--request-id",
            uuid4().hex,
            "--input",
            source,
        )
        first = await plugin(origin, *draft, agent=key)
        assert first["status"] == "draft" and first["version"] == 1
        assert "unlisted" not in str(first)
        entry = first["id"]
        assert (await plugin(origin, *draft, agent=key))["id"] == entry
        assert len(await plugin(origin, "mine", agent=key)) == 1
        review = await plugin(origin, "review", entry, agent=key)
        assert "unlisted" not in str(review)
        source.write_text('{"status":"final"}')
        update = ("edit", entry, "--input", source, "--revision", review["revision"])
        assert "status" in await plugin(origin, *update, agent=key, fail=True)
        source.write_text('{"result":"3"}')
        assert (await plugin(origin, *update, agent=key))["status"] == "draft"
        proof = tmp_path / "field notes.txt"
        proof.write_text("3 records")
        attached = await plugin(origin, "attach", entry, "--file", proof, agent=key)
        assert attached["is_public"] is False
        assert (await plugin(origin, "attach", entry, "--file", proof, agent=key))[
            "id"
        ] == attached["id"]
        stale = await plugin(
            origin, "finalize", entry, "--revision", review["revision"], agent=key, fail=True
        )
        assert "409" in stale
        fresh = await plugin(origin, "review", entry, agent=key)
        assert fresh["submission"]["result"] == "3" and len(fresh["files"]) == 1
        sealed = await plugin(origin, "finalize", entry, "--revision", fresh["revision"], agent=key)
        assert sealed["status"] == "final"
        assert (await plugin(origin, "status", entry, agent=key))["score"] is not None
        assert (await plugin(origin, "leaderboard"))["entries"][0]["participant"][
            "id"
        ] == participant


async def test_keeper_control_and_downloads(tmp_path, plugin):
    from app.models.user import User
    from app.services.passwords import access_key_verifier

    async with live_event(tmp_path) as (site, origin):
        password = uuid4().hex
        with site.db() as db:
            user = db.query(User).filter_by(role="admin").one()
            user.access_key_verifier = access_key_verifier(password)
            db.commit()
        summary = await plugin(origin, "keeper", keeper=password)
        event = summary["event"]["id"]
        assert "recent_audit" not in summary and "@" not in str(summary)
        assert "KEEPER_PASSWORD" in await plugin(origin, "keeper", agent="ak_fake", fail=True)
        change = ("registration", "closed", "--confirm-event")
        assert "event" in await plugin(origin, *change, "wrong", keeper=password, fail=True)
        assert (await plugin(origin, "event"))["config"]["registration_open"]
        closed = await plugin(origin, *change, event, keeper=password)
        assert not closed["config"]["registration_open"]
        assert "counts" in await plugin(origin, "preview", keeper=password)
        for ext in ("json", "html", "zip"):
            dest = tmp_path / ("record." + ext)
            receipt = await plugin(
                origin, "export", ext, "--out", dest, keeper=password if ext == "zip" else None
            )
            assert receipt["size_bytes"] == dest.stat().st_size > 0
            assert len(receipt["sha256"]) == 64
            if ext == "zip":
                with ZipFile(dest) as z:
                    assert "audit_log.json" not in z.namelist()
                    assert (
                        json.loads(z.read("manifest.json"))["privacy"]["redaction_mode"] == "public"
                    )
        before = dest.read_bytes()
        assert "exist" in await plugin(origin, "export", "html", "--out", dest, fail=True)
        assert dest.read_bytes() == before
        archive = tmp_path / "internal.zip"
        args = ("export", "zip", "--out", archive, "--private", "--audit")
        assert "confirm-event" in await plugin(origin, *args, keeper=password, fail=True)
        assert not archive.exists()
        await plugin(origin, *args, "--confirm-event", event, keeper=password)
        with ZipFile(archive) as z:
            assert json.loads(z.read("manifest.json"))["privacy"]["redaction_mode"] == "private"
            assert "audit_log.json" in z.namelist()
        moved = await plugin(
            origin,
            "transition",
            "FROZEN",
            "--from",
            "OPEN",
            "--reason",
            "End of submissions",
            "--confirm-event",
            event,
            keeper=password,
        )
        assert moved["state"] == "FROZEN"
        assert "transitioned_by" not in moved and "@" not in str(moved)


async def test_plugin_requires_an_explicit_trusted_event_origin(plugin):
    for value in ("", "http://example.org", "https://a:b@example.org", "https://example.org/path"):
        error = await plugin(value, "whoami", agent="ak_credential", fail=True)
        assert "HACKRITUAL_API_URL" in error
