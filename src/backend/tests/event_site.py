"""An isolated SQLite event for concurrency and multi-session journeys."""

import asyncio
import socket
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import uvicorn
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@dataclass
class Site:
    client: AsyncClient
    db: sessionmaker
    admin: dict[str, str]
    app: FastAPI

    async def petition(self, name: str) -> str:
        res = await self.client.post(
            "/api/applications", json={"name": name, "email": f"{uuid4()}@example.com"}
        )
        assert res.status_code == 201, res.text
        return res.json()["id"]

    async def approve(self, petition_id: str) -> dict[str, str]:
        from app.models.user import User
        from app.services.auth import create_jwt

        res = await self.client.post(
            f"/api/admin/applications/{petition_id}/approve", headers=self.admin
        )
        assert res.status_code == 200, res.text
        with self.db() as db:
            user = db.get(User, res.json()["user"]["id"])
            return {"Authorization": f"Bearer {create_jwt(user)}"}

    async def admit(self, name: str) -> dict[str, str]:
        return await self.approve(await self.petition(name))

    async def configure(self, **changes):
        res = await self.client.patch("/api/admin/event/config", headers=self.admin, json=changes)
        assert res.status_code == 200, res.text
        return res.json()

    async def roster(self):
        res = await self.client.get("/api/admin/roster", headers=self.admin)
        assert res.status_code == 200, res.text
        assert "no-store" in res.headers["cache-control"]
        return res.json()


@asynccontextmanager
async def isolated_event(tmp_path):
    from app.config import settings
    from app.database import Base, get_db
    from app.main import create_app
    from app.models.event import Event
    from app.models.user import User
    from app.services.auth import create_jwt

    engine = create_engine(f"sqlite:///{tmp_path / 'event.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as db:
        now = datetime.now(UTC)
        admin = User(email="admin@event.test", role="admin")
        db.add_all(
            [
                admin,
                Event(
                    id=settings.event_id,
                    title="Live event",
                    type="hackathon",
                    state="OPEN",
                    start_at=now - timedelta(days=1),
                    end_at=now + timedelta(days=2),
                ),
            ]
        )
        db.commit()
        headers = {"Authorization": f"Bearer {create_jwt(admin)}"}

    def database():
        with factory() as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = database
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield Site(client, factory, headers, app)
    finally:
        engine.dispose()


@asynccontextmanager
async def live_event(tmp_path):
    """Serve the same disposable app to external clients without running the worker."""
    async with isolated_event(tmp_path) as site:
        config = uvicorn.Config(
            site.app, lifespan="off", access_log=False, log_config=None, ws="none"
        )
        server = uvicorn.Server(config)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            task = asyncio.create_task(server.serve(sockets=[sock]))
            try:
                async with asyncio.timeout(10):
                    while not server.started:
                        if task.done():
                            await task
                            raise RuntimeError("Disposable event did not start")
                        await asyncio.sleep(0.01)
                yield site, f"http://127.0.0.1:{sock.getsockname()[1]}"
            finally:
                server.should_exit = True
                await asyncio.wait_for(task, 10)
