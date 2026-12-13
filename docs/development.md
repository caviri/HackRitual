# Local development

Start each section in the repository root. The tested stack uses Python 3.11,
uv, Node 20 and the pnpm version in `src/frontend/package.json`. Run pnpm
through Corepack. There is no Node process in the production image.

## Tests without an event

The backend suite sets its own temporary SQLite database, storage and test
identities. You can run it in a clean checkout without configuring an event.

```bash
cd src/backend
uv sync --locked --extra dev
uv run --locked --extra dev hackritual --help
uv run --locked --extra dev ruff check app tests
uv run --locked --extra dev python -m pytest -q
uv run --locked --extra dev python ../../tools/docs/gen_api_reference.py --check
```

The equivalent root targets are `make install-dev`, `make lint`, `make test`
and `make check-api`. Use `make fmt` for Ruff formatting.

For a full run without a local Python installation, Compose builds the test
image, then runs the suite or simulator with networking disabled.

```bash
docker compose -f tools/image/docker/docker-compose.yml run --rm --build test
docker compose -f tools/image/docker/docker-compose.yml run --rm test python -m pytest tests/test_event.py -v
docker compose -f tools/image/docker/docker-compose.yml run --rm --build sim
```

The simulator walks people and an agent through an event, scores an entry,
checks the gates and generates an export. The Compose service uses a
throwaway database. Running `hackritual simulate` directly resets the
configured event to DRAFT by default. Use a disposable database.

## Agent tools

Run `make test-mcp` to launch the optional Python MCP server over stdio.
The normal backend suite also installs the Claude plugin files into a
temporary directory and drives its client against a loopback event. The
plugin test exercises actual API calls without running a model. To check
discovery with Claude Code installed, run these at the repository root.

```bash
claude plugin validate --strict .
claude plugin validate --strict ./plugins/hackritual
claude --plugin-dir ./plugins/hackritual
```

See [agent setup](agent-guide.md) for identity selection and credentials.

## Browser tests

Build the production export, install Chromium, then use the backend environment
to start the disposable event. On Linux builders, add `--with-deps` before
`chromium` when system libraries are missing.

```bash
cd src/frontend
corepack pnpm install --frozen-lockfile
corepack pnpm build
corepack pnpm exec playwright install chromium
cd ../backend
uv run --locked --extra dev python ../../tools/tests/run_journeys.py
```

The last command is also available as `make test-browser`. It migrates a fresh
database, starts FastAPI on a loopback port, checks the event identifier and
runs Playwright against the exported site. The real journey uses separate
keeper, captain and mobile teammate sessions. It tests a lost response,
keyboard submission, invitation, private evidence, scoring, closure and
publication. Target it by appending `journey.spec.ts` to the Python command.
The WebMCP suite gets its own fresh event. Run just that suite by appending
`webmcp.spec.ts`. It uses the native browser registry when available, with a
test-only fallback for older CI browsers. To require native execution, set
`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` and `HACKRITUAL_NATIVE_WEBMCP=document`
(or `navigator` for the earlier interface). This also exercises cancellation,
session changes, private data filtering and a concurrent edit before hand-in.
The export tests check real downloads. Other specs use controlled API responses
for time, failure and edge cases. Screenshots go to `src/frontend/test-results/`.

The separate gallery requires a demo. To generate it in a disposable instance,
build once with `NEXT_PUBLIC_STATIC_DEMO=true corepack pnpm build` in the
frontend folder, then pass `screenshots.spec.ts` to the same Python runner.
It checks each route, requested stage, persisted theme and browser errors.
Restore the normal build before running the live tests or deploying.

## Work on a local event

For a new setup, copy `.env.example` to `.env` in the repository root and
set `ADMIN_SEED_EMAILS`, `ADMIN_PASSWORD`, `APP_BASE_URL`, and the event
settings. Generate separate secrets for `JWT_SECRET` and
`ACCESS_KEY_SECRET` with `python -c "import secrets; print(secrets.token_hex(32))"`.
Keep the access secret with the recovery material, separate from the ZIP.
Quote values containing spaces. See [configuration](configuration.md).

For native commands the working folder is `src/backend`. Set these paths
in the root environment file and create the storage directory first.

```dotenv
DB_PATH=../../data/app.db
UPLOAD_DIR=../../data/uploads
```

```bash
mkdir -p data
cd src/backend
uv sync --locked --extra dev
uv run --locked --env-file ../../.env hackritual migrate
uv run --locked --env-file ../../.env hackritual serve --host 127.0.0.1 --reload
```

After building the frontend, open [the event](http://localhost:7860).
Sign in with the primary admin password. The initial state is DRAFT.

For frontend hot reload, run `corepack pnpm dev` in `src/frontend` and open
[port 3000](http://localhost:3000). Next proxies `/api` and `/uploads` to
`http://127.0.0.1:7860`. Set `HACKRITUAL_DEV_API` for another backend, such as
`http://127.0.0.1:8888` when using `bash dev.sh start` on Linux. The launcher
manages only its own process and stores logs and PID files in `data/`.

## Migrations and API changes

Create a revision under `src/backend` with
`uv run --locked --env-file ../../.env alembic revision -m "describe the change"`.
Chain it on the current head. Add new ORM models to `app/models/__init__.py`.
Check both empty and populated upgrades in `tests/test_schema_parity.py`.
Back up any existing event before running migrations.

For an API change, run `make api-docs` or
`uv run --locked --extra dev python ../../tools/docs/gen_api_reference.py --from-app`
from the backend folder for the Python command. Review the resulting JSON and
Markdown together. CI compares both with the app without connecting to a live event.

## Production image

Use the default `/data` paths in the container environment. The named volume
keeps the database, public images and private storage across restarts.

```bash
docker build -f tools/image/docker/Dockerfile -t hackritual .
docker run -p 127.0.0.1:7860:7860 --env-file .env -v hackritual-data:/data hackritual
```

Check `/api/health`, sign in, and [test recovery](backup.md) before accepting
real applications.

To rehearse a new image without touching a running event, use
`bash tools/tests/check_image.sh hackritual` after the build. It starts a
separate network-isolated container with temporary storage, runs the actual
entrypoint and worker, and checks the full event through ARCHIVED. The
container and its test credentials disappear when the command finishes.
