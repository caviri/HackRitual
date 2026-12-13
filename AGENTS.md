# AGENTS.md

Guidance for AI coding agents working in this repository. This is the canonical
agent guide; `CLAUDE.md` points here. Read it before making changes.

## What this is

HackRitual is a **portable, single-container** event platform for hackathons and
time-bounded collaborative invention. SQLite stores event records. Recovery
also requires the file trees, scoring modules and the separate sign-in secret.
See `docs/backup.md` before replacing a deployment.

**Single container, single process, single SQLite file.** A FastAPI backend serves
both the REST API and a Next.js static export. No Node.js runtime, no external DB,
no sidecar processes in production. Deploy target is Hugging Face Spaces (Docker
runtime), port 7860.

## Repository layout

```
src/backend/  FastAPI app, the source of truth for all behavior
  app/        application package (see "Backend key files")
  alembic/    migrations  (alembic.ini lives at src/backend/alembic.ini)
  tests/      pytest suite
  pyproject.toml, uv.lock
src/frontend/ Next.js 14 (static export), pnpm, Tailwind, Playwright
  src/app/    route segments (admin, participants, teams, submissions, …)
  src/components, src/lib, src/styles
docs/         architecture, data-model, event-lifecycle, api, deployment, writing-style
tools/image/docker/    Dockerfile, entrypoint and Compose services
tools/tests/           isolated browser test runner
.claude-plugin/        Claude Code marketplace
plugins/hackritual/    installable skills and standalone Python client
TODO.md                readiness checklist and follow-up work
```

## Commands

Run from the repo root via `make`, or from `src/backend/` with `uv run`.

```bash
# Setup
make install-dev          # install all deps including dev/test tools (uv sync --extra dev)

# Development
make serve                # dev server, hot-reload, port 7860
make migrate              # Alembic migrations (upgrade head)

# Testing
make test                 # full backend suite
cd src/backend && uv run --locked --extra dev python -m pytest -v                    # all tests, verbose
cd src/backend && uv run --locked --extra dev python -m pytest tests/test_auth.py -v # one file
cd src/backend && uv run --locked --extra dev python -m pytest -k "test_name" -v     # one test by name

# Code quality
make lint                 # ruff check
make fmt                  # ruff format

# Diagnostics
make health               # health of a running server
make info                 # current config, secrets masked
```

The `hackritual` CLI (Typer) is available after `uv sync`:

```bash
cd src/backend && uv run --locked --env-file ../../.env hackritual serve --reload
cd src/backend && uv run --locked --env-file ../../.env hackritual migrate      # also: health, info
```

### Tests & simulation in Docker

The compose file carries two profiled helper services so the suite and the
end-to-end simulator both run in a container (no local Python needed):

```bash
docker compose -f tools/image/docker/docker-compose.yml run --rm --build test    # full backend suite
docker compose -f tools/image/docker/docker-compose.yml run --rm --build test python -m pytest tests/test_event.py -v
docker compose -f tools/image/docker/docker-compose.yml run --rm --build sim     # the Rite of Many Hands — full lifecycle sim
```

The **ritual simulator** (`src/backend/app/services/ritual_sim.py`, also
`hackritual simulate`) summons human + machine agents and drives one event
through every state over the real REST API — registration, team formation, the
state-machine wards, and the audit chronicle. It's both a living demo and an
end-to-end test (`tests/test_ritual_sim.py`). The phase coordinator (`PHASES`)
is data-driven; the phases already run the full arc — register, form teams,
propose projects, offer submissions (auto-scored), weigh the leaderboard, and
advance the ritual to ARCHIVED. New phases slot in by adding a method and a
`PHASES` entry.

### Frontend

```bash
cd src/frontend
corepack pnpm install --frozen-lockfile
corepack pnpm dev                    # port 3000, proxy to FastAPI on 7860
corepack pnpm build                  # production static export
corepack pnpm exec playwright install chromium
cd ../..
make test-browser                    # disposable event and isolated test credentials
make test-mcp                        # optional agent bridge over stdio
make check-api                       # OpenAPI and Markdown drift
make api-docs                        # regenerate both from the FastAPI app
```

Use **pnpm** (pinned via `packageManager`), not npm or yarn. Node 20+.

## Integrations

Keep each Claude Code skill under `plugins/hackritual/skills/<name>/SKILL.md`.
Its standalone client ships with the plugin and must work outside a checkout.
Run `claude plugin validate --strict .` and
`claude plugin validate --strict ./plugins/hackritual` after manifest changes.
The [agent guide](docs/agent-guide.md) covers the separate browser session,
keeper and API-key paths. Recheck both browser authorization and server
permissions when adding a WebMCP action.

## Backend key files

- `src/backend/app/main.py` — FastAPI factory (`create_app()`), lifespan (DB seeding), CORS, static mount
- `src/backend/app/config.py` — `Settings` (pydantic-settings); module-level singleton `settings`. Fails fast at import if required env vars are missing. Requires `ADMIN_SEED_EMAILS` and `ADMIN_PASSWORD`.
- `src/backend/app/database.py` — SQLAlchemy engine with WAL/FK/busy_timeout pragmas, `SessionLocal`, `get_db()` dependency
- `src/backend/app/cli.py` — Typer CLI (`serve`, `migrate`, `health`, `info`)
- `src/backend/app/models/` — SQLAlchemy ORM models (all imported in `models/__init__.py` so Alembic sees them)
- `src/backend/app/routers/` — one module per domain (`health`, `auth`, `users`, `applications`, `participants`, …)
- `src/backend/app/services/` — business logic with no HTTP concerns (`auth.py`, `passwords.py`, `applications.py`, `participants.py`, `audit.py`)
- `src/backend/app/schemas/` — Pydantic request/response models
- `src/backend/app/middleware/auth.py` — `get_current_user`, `require_admin`, `require_role` dependencies
- `src/backend/tests/conftest.py` — session-scoped fixtures that inject a temp SQLite DB and minimal env vars; no real `.env` needed for tests

Keep HTTP concerns in routers, business logic in services. Add new ORM models to
`models/__init__.py` or Alembic will not see them.

## Domain model

### Event lifecycle

`DRAFT → OPEN → FROZEN → FINAL → ARCHIVED`. A single `Event` record is created at
startup from env vars. Participant registration is only allowed in `DRAFT` or `OPEN`.
See `docs/event-lifecycle.md` for the full state machine.

### Auth flow

Each user holds one generated access password (`word-word-NNNN`). Only its
HMAC-SHA256 verifier is stored in the unique `users.access_key_verifier` column.
Keep `ACCESS_KEY_SECRET` stable and separate from the database and JWT signing
key. See `docs/configuration.md` for upgrades and recovery. The password alone
identifies the user at `POST /api/auth/login`. On success a JWT is issued as an HTTP-only cookie
(`session`). The middleware also accepts `Authorization: Bearer <token>` for
API/agent access. Failed logins are throttled in memory: 10 per IP per 15 min
(load-bearing — it is what makes the password entropy sufficient).

Visitors petition at `POST /api/applications` or arrive via the admin CSV
import. Return keys only in approval, import and reissue responses. The keeper
delivers them by hand through `/admin/applications/`. The platform sends no email.
The first `ADMIN_SEED_EMAILS` address gets its password re-synced from
`ADMIN_PASSWORD` on every boot — the lockout recovery path.

### Storage

- SQLite at `DB_PATH` (default `/data/app.db`), WAL mode
- Processed public images at `UPLOAD_DIR` (default `/data/uploads`)
- Private originals and evidence at `PRIVATE_UPLOAD_DIR`, recovery ZIPs at `BACKUP_DIR`
- Keep both trees outside the public directory. Preserve the key secret separately.
- The health endpoint reports `persistent_storage: false` if `/data` is not a
  persistent mount — expected in dev

## Testing conventions

- Tests use `pytest-asyncio`; the `client` fixture is an async `httpx.AsyncClient`
  wired via `ASGITransport`.
- The `_set_env` session fixture sets all required env vars **before any app module
  is imported** — never import app modules at module level in test files. Import
  them inside the test function or fixture.
- `pydantic-settings` env var overrides take precedence over constructor kwargs;
  session-scoped env is intentional.
- Run `make lint` and `make fmt` before considering a change done. Add or update
  tests for behavioral changes.

## Writing style

This project has a deliberate voice: hacker culture meets ritual ceremony — "a
wizard who also reads RFCs." Earnest, technically precise, dry, never corporate; no
emoji, no exclamation marks, no marketing speak. The ritual metaphor (summon,
dispel, bind, the gathered) must always still make technical sense. This applies to
docs, changelog entries, comments, and user-facing strings — **not** to code
identifiers, which stay conventional and descriptive. See `docs/writing-style.md`.

## Status

See `TODO.md` for the readiness checklist. Update it and `CHANGELOG.md` when
behavior changes. The deployed client uses live server state unless a separate
preview was built with `NEXT_PUBLIC_STATIC_DEMO=true`. Never turn a network
failure into a simulated success.

Chain schema changes on the current Alembic head in
`src/backend/alembic/versions/`. The schema parity tests compare a fresh
upgrade with ORM metadata and exercise an upgrade with existing work.
Keep key and backup migration instructions in `docs/configuration.md` and
`docs/backup.md`. Verify the static export and the browser journeys after API changes.

The frontend builds in Docker with `MSYS_NO_PATHCONV=1 docker run --rm -v
"$PWD/src/frontend":/app -w /app node:20-alpine sh -c "corepack enable && corepack
prepare pnpm@9.12.3 --activate && pnpm install --frozen-lockfile && pnpm build"`
(the `MSYS_NO_PATHCONV` prefix matters on Windows/Git Bash — see memory).

The `corepack prepare pnpm@9.12.3 --activate` step is **required**: bare `corepack
enable` resolves to the latest pnpm (11.x), which needs Node 22 and dies on
`node:20-alpine` with `ERR_UNKNOWN_BUILTIN_MODULE: node:sqlite`. Pin to the
`packageManager` version (pnpm 9.12.3) before installing. This applies to the
production image too — `tools/image/docker/Dockerfile` runs the same `corepack
prepare … --activate` in its frontend stage. On PowerShell, drop the
`MSYS_NO_PATHCONV` prefix and use a literal mount path (`-v
"C:\path\to\src\frontend:/app"`); `${PWD}` does not expand reliably there.

Full production image (frontend + backend, the HF target):
`docker build -f tools/image/docker/Dockerfile -t hackritual .` (context = repo
root). HF Spaces require the Dockerfile at the repo root, so the sync workflow
(`.github/workflows/sync-to-hf.yml`) copies it there before pushing.
