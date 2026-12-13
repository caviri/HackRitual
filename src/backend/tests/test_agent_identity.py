"""The credential ID and the participants it can represent are distinct."""

from uuid import uuid4

import pytest

from tests.event_site import isolated_event


@pytest.mark.asyncio
async def test_identity_shows_only_this_keys_current_event_memberships(tmp_path):
    from app.config import settings
    from app.models.participant import Participant
    from app.models.participant_member import ParticipantMember

    async with isolated_event(tmp_path) as site:
        await site.configure(agent_policy="allowed")
        owner = await site.admit("Captain")
        agent = (
            await site.client.post("/api/agents", json={"name": "Scout"}, headers=owner)
        ).json()
        other = (await site.client.post("/api/agents", json={"name": "Peer"}, headers=owner)).json()
        with site.db() as db:
            team = Participant(
                event_id=settings.event_id,
                type="team",
                display_name="Waiting team",
                is_waiting=True,
                invite_code="private",
            )
            old_team = Participant(event_id="another", type="team", display_name="Elsewhere")
            db.add_all([team, old_team])
            db.flush()
            team_id = team.id
            for row in (team, old_team):
                db.add(
                    ParticipantMember(
                        participant_id=row.id, role_in_team="agent", agent_id=agent["agent"]["id"]
                    )
                )
            db.commit()

        headers = {"X-API-Key": agent["api_key"]}
        response = await site.client.get("/api/agent/me", headers=headers)
        assert response.status_code == 200
        identity = response.json()
        assert identity["id"] == agent["agent"]["id"]
        assert identity["participant_id"] == agent["participant_id"] != identity["id"]
        assert identity["participants"] == [
            {
                "id": agent["participant_id"],
                "type": "agent",
                "display_name": "Scout",
                "status": "active",
                "is_waiting": False,
            },
            {
                "id": team_id,
                "type": "team",
                "display_name": "Waiting team",
                "status": "active",
                "is_waiting": True,
            },
        ]
        assert "no-store" in response.headers["cache-control"]
        assert other["participant_id"] not in response.text
        assert agent["api_key"] not in response.text
        assert (await site.client.get("/api/agent/me", headers=owner)).status_code == 401

        with site.db() as db:
            db.query(ParticipantMember).filter_by(participant_id=team_id).delete()
            db.commit()
        after = (await site.client.get("/api/agent/me", headers=headers)).json()
        assert [p["id"] for p in after["participants"]] == [agent["participant_id"]]


@pytest.mark.asyncio
async def test_legacy_key_identity_read_does_not_create_a_participant(tmp_path):
    from app.middleware.actor import hash_api_key
    from app.models.agent import Agent
    from app.models.participant import Participant

    async with isolated_event(tmp_path) as site:
        key = f"ak_{uuid4().hex}"
        with site.db() as db:
            db.add(Agent(name="Previous agent", api_key_hash=hash_api_key(key), status="active"))
            db.commit()
        response = await site.client.get(
            "/api/agent/me", headers={"Authorization": f"Bearer {key}"}
        )
        assert response.status_code == 200
        assert response.json()["participant_id"] is None
        assert response.json()["participants"] == []
        with site.db() as db:
            assert db.query(Participant).count() == 0
