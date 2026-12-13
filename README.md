# HackRitual

> *Gather your participants. Forge something from nothing. Export the artefact. Dispel the container.*

HackRitual is a **portable, single-container** event platform for hackathons and
time-bounded collaborative invention. One FastAPI process serves the REST API
and a Next.js static export. Production needs no Node.js runtime.

SQLite holds the event records. Uploaded files and scoring modules live beside
the database by default. Before shutting down, export the event for participants
and take a separate [recovery snapshot](docs/backup.md) for the organizers.
Keep the sign-in secret separate from that snapshot.

**See the demo** → [katospiegel-hackritual.hf.space](https://katospiegel-hackritual.hf.space/) ·
**Docs** → [caviri.github.io/HackRitual](https://caviri.github.io/HackRitual/)

---

## The ritual states

```
DRAFT → OPEN → FROZEN → FINAL → ARCHIVED
```

Keepers configure the event in `DRAFT`. Registration, team changes and
proposals have independent windows. Participants edit and seal work in
`OPEN`. Scoring may continue in `FROZEN`. Only final entries count, and
`FINAL` locks the verdict. See the [event lifecycle](docs/event-lifecycle.md).

---

## How people join

1. Visitors apply at **`/apply/`**. Organizers can customize the questions,
   import a CSV, and set individual and team capacity in the keeper console.
2. Approve applications at **`/admin/applications/`**. The delivery panel shows
   each new key **once**. Copy the message or open it in your mail client
   before leaving the panel. HackRitual sends no email.
3. Sign in at **`/signin/`** with the key. A waiting-list key lets people check
   their status. A keeper can replace a lost key, which invalidates the old one.
4. Join a team by invite code or work solo. Choose the submitting identity
   before saving a draft. A successful hand-in shows a server receipt.

The first address in `ADMIN_SEED_EMAILS` uses `ADMIN_PASSWORD` on every boot.
Keep `ACCESS_KEY_SECRET` stable and back it up separately. See
[configuration and key recovery](docs/configuration.md).

---

## Screenshots

| | |
|---|---|
| ![Landing](docs/screenshots/home.png) | ![Projects](docs/screenshots/projects.png) |
| ![Submissions](docs/screenshots/submissions.png) | ![Admin console](docs/screenshots/admin.png) |

---

## Quick start

Use Python 3.11, uv, Node 20 and Corepack. Start at the repository root.
For a first installation, copy `.env.example` to `.env`, set the admin credentials,
and generate independent random values for `JWT_SECRET` and `ACCESS_KEY_SECRET`.
For native development set `DB_PATH=../../data/app.db` and
`UPLOAD_DIR=../../data/uploads` relative to `src/backend`.

```bash
mkdir -p data
cd src/frontend
corepack pnpm install --frozen-lockfile
corepack pnpm build
cd ../backend
uv sync --locked --extra dev
uv run --locked --env-file ../../.env hackritual migrate
uv run --locked --env-file ../../.env hackritual serve --host 127.0.0.1
```

Open [the local event](http://localhost:7860) and sign in with `ADMIN_PASSWORD`.
For a disposable rehearsal, run `make test` or follow the
[browser test guide](docs/development.md#browser-tests). Neither needs a real event.

**Upgrading an existing event**. Take a protected copy of the database and
uploads first. The migration replaces readable login keys with verifiers and
cannot be reversed. Preserve the matching secret outside the event volume.
Follow the [recovery checklist](docs/backup.md) before replacing a live instance.

---

## Run in Docker

Use the `/data` paths from `.env.example` and a persistent volume writable by
UID 1000. The entrypoint runs migrations before serving the site.

```bash
docker build -f tools/image/docker/Dockerfile -t hackritual .
docker run -p 127.0.0.1:7860:7860 --env-file .env -v hackritual-data:/data hackritual
curl http://localhost:7860/api/health
```

Or via compose: `docker compose -f tools/image/docker/docker-compose.yml up --build`.

---

## Deploy to Hugging Face Spaces

The deploy target. One Space, one event, one container.

1. Create a new Space — SDK: **Docker**.
2. Enable **Persistent Storage** — without it the event memory is lost on restart.
3. Set the environment variables from `.env.example` as Space secrets.
4. Push this repository to the Space.
5. Verify: `https://<your-space>.hf.space/api/health`.

HF reads the Space card (`sdk: docker`, `app_port: 7860`) from YAML frontmatter at
the top of the README. To keep this README clean on GitHub, that card lives in
`hf-space-header.yml` and the sync workflow prepends it to the README only when
pushing to the Space. Full guide: [docs/deployment.md](docs/deployment.md).

---

## Run an event with Claude Code

From a checkout, run `claude --plugin-dir ./plugins/hackritual`. To install the
published plugin from the repository's default branch, run these commands in
Claude Code.

```text
/plugin install hackritual --marketplace caviri/HackRitual
/reload-plugins
```

The plugin uses Python 3.11+ and the event origin in `HACKRITUAL_API_URL`.
Give agents `HACKRITUAL_API_KEY` for `/hackritual:participate` and
`/hackritual:submit`. Keepers use `/hackritual:manage` and
`/hackritual:export` with `HACKRITUAL_KEEPER_PASSWORD` in a separate session.
Keep credentials out of prompts, settings committed to Git and shared files.

Browsers that support **WebMCP** can use the signed-in site and ask for
approval on the page. See [agent setup](docs/agent-guide.md) for browser
tools, the optional stdio MCP server and the REST workflow.

## Save the results

Go to **Admin → Event exports** at `/admin/#exports`. Keepers can preview
counts and sizes, save HTML or JSON, or create a public ZIP. Extract it and
open `index.html` offline. Private records and [recovery snapshots](docs/backup.md)
belong on protected storage.

---

## Architecture

One container, one process, one SQLite file.

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.11 / FastAPI |
| Frontend | Next.js 14 static export, served by FastAPI |
| Database | SQLite (WAL) + Alembic |
| Auth | Admin-distributed access passwords → JWT in an HTTP-only cookie |
| Container | Single Docker image, port 7860 |

---

## Documentation

| Document | Description |
|----------|-------------|
| [AGENTS.md](AGENTS.md) | Canonical guide — commands, architecture, conventions |
| [docs/architecture.md](docs/architecture.md) | System design and request flows |
| [docs/event-lifecycle.md](docs/event-lifecycle.md) | The state machine |
| [docs/api.md](docs/api.md) | REST reference (interactive at `/api/docs`) |
| [docs/configuration.md](docs/configuration.md) | Environment-variable reference |
| [docs/deployment.md](docs/deployment.md) | HF Spaces, Docker, local |
| [docs/admin-guide.md](docs/admin-guide.md) · [docs/agent-guide.md](docs/agent-guide.md) | Running an event · bot/agent API |
| [docs/backup.md](docs/backup.md) | Snapshots and offline recovery |
| [docs/development.md](docs/development.md) | Development and verification |
| [TODO.md](TODO.md) | Event readiness and follow-up work |
| [CHANGELOG.md](CHANGELOG.md) | Changes |

---

## Status

CI checks the CLI, migrations, API contract, backend suite, static build and
browser journeys. See [TODO.md](TODO.md) for the readiness review and remaining
operator checks.

Licensed under the [MIT License](LICENSE).
