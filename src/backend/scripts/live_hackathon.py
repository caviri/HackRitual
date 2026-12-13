"""Rehearse a complete event against a disposable production container.

Run tools/tests/check_image.sh from the repository root. This script uses the
container's own database, worker, rate limits, migrations and HTTP endpoints.
It refuses to start unless both sides identify a fresh test event.
"""

from __future__ import annotations

import asyncio
import sys

from httpx import AsyncClient

from app.config import settings
from app.services.ritual_sim import PHASES, Ritual

BASE = "http://127.0.0.1:7860"
TEST_EVENT = "hackritual-live-test"

_results: list[tuple[bool, str]] = []


def check(ok: bool, label: str) -> None:
    _results.append((bool(ok), label))
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")


def say(msg: str) -> None:
    print(msg)


async def wait_for_health(client: AsyncClient, tries: int = 30) -> dict:
    for _ in range(tries):
        try:
            r = await client.get("/api/health")
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        await asyncio.sleep(1)
    raise RuntimeError("server never became healthy")


async def check_worker(client: AsyncClient, admin: dict) -> None:
    """Exercise the real worker while automatic and manual judging are legal."""
    rescore = await client.post("/api/admin/scoring/rescore-all", headers=admin)
    queued = rescore.raise_for_status().json()["queued"]
    check(queued >= 1, f"rescore-all enqueued tasks ({queued})")
    for _ in range(30):
        status = (
            (await client.get("/api/admin/queue/status", headers=admin)).raise_for_status().json()
        )
        if not status["queued"] and not status["running"] and status["done"] >= queued:
            check(True, "worker drained the scoring queue")
            return
        await asyncio.sleep(1)
    raise RuntimeError("The worker did not complete the scoring queue.")


async def main() -> int:
    print("\n=== HackRitual — full autonomous hackathon test (LIVE) ===\n")
    if settings.event_id != TEST_EVENT or settings.demo_stages:
        raise RuntimeError("Run the rehearsal in a disposable test container.")

    async with AsyncClient(base_url=BASE, timeout=30) as client:
        # ── Infrastructure ────────────────────────────────────────────────
        print("· Infrastructure")
        health = await wait_for_health(client)
        check(health.get("status") == "ok", "health endpoint returns ok")
        check(health.get("db_ok") is True, "database reachable (migrated)")
        if health.get("event_id") != TEST_EVENT or health.get("event_state") != "DRAFT":
            raise RuntimeError("Refusing to write to an existing event.")
        home = await client.get("/")
        check(home.status_code == 200 and "<main" in home.text, "static frontend is served")

        ev = await client.get("/api/event")
        check(
            "x-ratelimit-limit" in {k.lower() for k in ev.headers},
            "rate-limit headers present on API responses",
        )

        # ── The ritual: admin + participants + agent, full lifecycle ───────
        print("\n· Running the ritual (admin, participants, agent)")
        rite = Ritual(client, lambda kind, message: say(f"    {message}"))
        await rite.summon_cast()
        for title, method in PHASES:
            say(f"\n  ── {title} ──")
            await getattr(rite, method)()
            if method == "phase_freeze":
                await check_worker(client, rite.admin_headers)
        await rite.chronicle()
        rep = rite.report
        rep.final_state = rep.states_visited[-1] if rep.states_visited else ""

        print("\n· Lifecycle assertions")
        check(rep.states_visited == ["OPEN", "FROZEN", "FINAL", "ARCHIVED"],
              "event walked OPEN → FROZEN → FINAL → ARCHIVED")
        check(rep.participants_created >= 3, f"participants registered ({rep.participants_created})")
        check(rep.teams_created >= 1 and rep.members_joined >= 1, "team formed and joined")
        check(rep.projects_proposed >= 2, f"projects proposed ({rep.projects_proposed})")
        check(rep.submissions_created >= 3, f"submissions offered ({rep.submissions_created})")
        check(rep.agent_submissions >= 1, "autonomous agent submitted via API key")
        check(rep.files_attached >= 1, "file attached to a submission")
        check(rep.dashboard_participants >= 1, "admin dashboard reported live metrics")
        check(rep.leaderboard_entries >= 1, "leaderboard ranked the offerings")
        check(rep.scores_overridden >= 1 and rep.top_score >= 95.0, "admin score override applied")
        check(rep.export_files >= 6, f"export artefact built ({rep.export_files} files)")
        check(rep.wards_held >= 4, f"state-machine wards held ({rep.wards_held})")
        check(rep.audit_entries >= 5, f"audit log inscribed ({rep.audit_entries})")

        admin = rite.admin_headers
        rescore = await client.post("/api/admin/scoring/rescore-all", headers=admin)
        check(rescore.status_code == 409, "archived scores reject queued changes")
        standings = (await client.get("/api/leaderboard")).raise_for_status().json()
        check(standings["entries"][0]["score"] == rep.top_score, "the sealed verdict is unchanged")

        # ── Metrics dashboard ──────────────────────────────────────────────
        print("\n· Metrics")
        m = await client.get("/api/admin/metrics", headers=admin)
        mok = m.status_code == 200 and m.json()["totals"]["submissions"] >= 1
        check(mok, "metrics dashboard reflects the event")

    # ── Verdict ────────────────────────────────────────────────────────────
    passed = sum(1 for ok, _ in _results if ok)
    total = len(_results)
    print(f"\n=== {passed}/{total} checks passed ===")
    failed = [label for ok, label in _results if not ok]
    if failed:
        print("FAILED:")
        for label in failed:
            print(f"  - {label}")
        return 1
    print("All checks passed — the ritual runs end to end on the live stack.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
