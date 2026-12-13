"""Run Playwright on an exported frontend and a disposable, migrated event.

Run with the backend Python environment after building src/frontend. Optional
arguments are Playwright spec filenames or flags for a focused run.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "src" / "backend"
FRONTEND = ROOT / "src" / "frontend"


def run() -> int:
    if not (FRONTEND / "out" / "index.html").is_file():
        raise SystemExit("Build the frontend with corepack pnpm build first.")
    corepack = shutil.which("corepack")
    if not corepack:
        raise SystemExit("Install Node with Corepack to run the browser suite.")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    event_id = f"journey-{secrets.token_hex(8)}"
    key = secrets.token_hex(16)
    with tempfile.TemporaryDirectory(prefix="hackritual-test-") as tmp:
        root = Path(tmp)
        env = {
            **os.environ,
            "PYTHONPATH": str(BACKEND),
            "APP_BASE_URL": base,
            "DB_PATH": str(root / "event.sqlite"),
            "UPLOAD_DIR": str(root / "uploads"),
            "PRIVATE_UPLOAD_DIR": str(root / "private"),
            "BACKUP_DIR": str(root / "backups"),
            "ACCESS_KEY_SECRET": secrets.token_hex(32),
            "JWT_SECRET": secrets.token_hex(32),
            "ADMIN_SEED_EMAILS": "operator@event.example",
            "ADMIN_PASSWORD": key,
            "DEMO_STAGES": "false",
            "AUTO_TRANSITIONS": "false",
            "ENABLE_WORKER": "false",
            "ENABLE_RATE_LIMIT": "false",
            "LOG_LEVEL": "WARNING",
            "EVENT_ID": event_id,
            "EVENT_TITLE": "Night train",
            "HACKRITUAL_BASE_URL": base,
            "HACKRITUAL_TEST_EVENT": event_id,
        }
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"], env=env, cwd=BACKEND, check=True
        )
        # Running in a thread also allows the SQLite pool to be closed cleanly
        # on Windows, where a virtualenv launcher can outlive its parent.
        os.environ.update(env)
        sys.path.insert(0, str(BACKEND))
        import uvicorn

        from app.database import engine

        server = uvicorn.Server(
            uvicorn.Config(
                "app.main:app",
                host="127.0.0.1",
                port=port,
                access_log=False,
                log_level="warning",
            )
        )
        worker = threading.Thread(target=server.run, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                if not worker.is_alive():
                    raise SystemExit("The temporary test server exited before startup.")
                try:
                    with urllib.request.urlopen(f"{base}/api/event", timeout=1) as response:
                        if json.load(response)["id"] != event_id:
                            raise SystemExit("Refusing to test an unrelated event.")
                        break
                except (urllib.error.URLError, TimeoutError):
                    time.sleep(0.15)
            else:
                raise SystemExit("The temporary event did not start within 40 seconds.")
            # WebMCP and the human journey both need to start in DRAFT.
            # The full theme gallery has a separate demo-only target.
            specs = sys.argv[1:] or sorted(
                p.name
                for p in (FRONTEND / "tests").glob("*.spec.ts")
                if p.name not in {"screenshots.spec.ts", "webmcp.spec.ts"}
            )
            output = [] if sys.argv[1:] else ["--output=test-results/site"]
            return subprocess.run(
                [corepack, "pnpm", "exec", "playwright", "test", "--workers=1", *output, *specs],
                cwd=FRONTEND,
                env=env,
            ).returncode
        finally:
            server.should_exit = True
            worker.join(timeout=15)
            engine.dispose()


if __name__ == "__main__":
    if not sys.argv[1:]:
        subprocess.run(
            [sys.executable, __file__, "webmcp.spec.ts", "--output=test-results/webmcp"],
            check=True,
        )
    raise SystemExit(run())
