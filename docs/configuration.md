# Configuration Reference

Deployment settings come from the process environment or a local `.env` file.
Native commands run from `src/backend` use `uv run --env-file ../../.env`.
Quote values with spaces, such as `EVENT_TITLE="Science weekend"`.
Startup validates the required variables. See `.env.example` in the repo root
for a template. A [draft event preset](#draft-event-presets) can supply the
public copy, feature settings and pages for each deployment.

> `ADMIN_SEED_EMAILS` and `ADMIN_PASSWORD` **must** both be set, or startup
> aborts (otherwise no one could ever log in).

## Required

| Variable | Description | Example |
|----------|-------------|---------|
| `APP_BASE_URL` | Public URL of the instance (CORS, secure-cookie detection) | `https://myevent.hf.space` |
| `JWT_SECRET` | Secret for signing JWTs. Must be stable across restarts. | `python3 -c "import secrets;print(secrets.token_hex(32))"` |
| `ADMIN_SEED_EMAILS` | Comma-separated admin emails; the first is the primary admin | `you@example.com` |
| `ADMIN_PASSWORD` | The primary admin's login password (min 8 chars) | `a-long-strong-phrase` |

## Admin seeding

| Variable | Default | Description |
|----------|---------|-------------|
| `ADMIN_SEED_EMAILS` | — | Comma-separated admin addresses. Startup restores the first address to active admin status and synchronizes its access key with `ADMIN_PASSWORD`. |
| `ADMIN_PASSWORD` | — | Login password for the primary admin |

## Access keys and recovery

Set `ACCESS_KEY_SECRET` in the deployment's secret store **before migrating**.
Generate a new value with `python3 -c "import secrets; print(secrets.token_hex(32))"`.
Use at least 32 characters and keep it independent of `JWT_SECRET` and
`ADMIN_PASSWORD`. Both the migration and the running server need the same value.

If the variable is absent, HackRitual generates a private file next to the
database, e.g. `/data/app.db.access-secret`. Copy the file's contents into the
secret store to move to an environment variable. Keep an independent copy in
an organizer-controlled password manager. Event backups exclude this file.
Before restoring a database, supply the original value as `ACCESS_KEY_SECRET`
or restore the file beside the database with owner-only permissions.

Migration `e1f2a3b4c5d6` converts existing access keys to HMAC-SHA256 verifiers.
Existing keys still work. Treat backups from before the upgrade as containing
readable credentials. Downgrading a populated database requires restoring such
a backup. If two old keys differ only in case or surrounding whitespace, the
upgrade stops before writing. Reissue one on the old release and retry.

To recover the first keeper, change `ADMIN_PASSWORD` and restart. If the
verifier secret is lost or changed, other users need fresh keys. The first
keeper can reissue them from **Applications → Approved**. For a seeded admin
without an application, find their ID with `GET /api/admin/users?search=…` and
call `POST /api/admin/users/{id}/regenerate-password` as the first keeper.
Deliver the key from that response. The users list will never show it.

## Draft event presets

Start with `presets/print-workshop.json` for a closed workshop or
`presets/garden-lab.json` for open registration with agents and automatic
scoring. Copy the file, edit it and run these commands in `src/backend`
(`/app/backend` inside the container) with the target event's environment.

```sh
python -m app.cli migrate
python -m app.cli preset presets/print-workshop.json --dry-run
python -m app.cli preset presets/print-workshop.json
python -m app.cli preset presets/garden-lab.json --dry-run
```

The last command previews switching to the second preset. Omit `--dry-run` to
apply it. Previews open SQLite read-only. If the database is missing, a preview
only validates the file. Applying to a newly migrated database creates the
draft with the ID, type and dates from the environment. Applying to an existing
event requires the same `EVENT_ID`, state `DRAFT` and demo mode off.

The version 1 JSON format accepts up to 1 MiB and requires all fields in the
examples. Unknown fields are rejected. Keep credentials, sample people and
private contact details out of the file. **All presentation text is public.**

- `title` and `public` set the event name, welcome, location, application
  instructions, organizer email and default theme. An explicit visitor theme
  choice takes precedence. Reload an open tab after applying a preset.
- `credential_subject` and `credential_intro` accept the placeholder `{event}`.
  The keeper's browser adds the recipient, issued key, sign-in link and safety
  instructions when preparing the message. People waiting for a seat receive
  a waiting-list message in place of these templates. Delivery remains manual.
- `features` sets `registration_open`, `agent_policy` and `auto_score`.
- `pages` can list up to 30 public Markdown pages. Each stable `slug` must
  use lowercase letters, digits and single hyphens between words. An empty
  list is valid.

On first import, existing pages and non-default settings stay in place. On
later imports, only values matching the previous import are replaced. The
report names the fields and pages it preserved. Hiding, moving, editing or
deleting an imported page protects that change. Omitting a page from a later
file leaves it in place. Review the preview before switching presets. A
successful change records one audit entry and a repeat without changes adds
none.

## Optional

| Variable | Default | Description |
|----------|---------|-------------|
| `EVENT_ID` | `hackritual-event` | Unique event id (no spaces). Seeds the event record on first boot. |
| `EVENT_TITLE` | `HackRitual` | Display title — editable afterwards in the admin panel ("event identity"). |
| `EVENT_START` | placeholder (2030) | ISO 8601 start — editable in the admin panel. |
| `EVENT_END` | placeholder (2030) | ISO 8601 end — editable in the admin panel. |
| `DB_PATH` | `/data/app.db` | SQLite database path |
| `UPLOAD_DIR` | `/data/uploads` | Upload directory |
| `EVENT_TYPE` | `hackathon` | Event type label |
| `LOG_LEVEL` | `INFO` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` \| `CRITICAL` |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm |
| `JWT_EXPIRE_MINUTES` | `1440` | Session lifetime (24 h) |
| `AUTO_TRANSITIONS` | `false` | Auto-advance DRAFT→OPEN at start, OPEN→FROZEN at end |
| `ENABLE_WORKER` | `true` | Run the in-process task queue worker + hourly cleanup sweep |
| `ENABLE_RATE_LIMIT` | `true` | Apply the IP/abuse rate-limit middleware (`X-RateLimit-*` headers) |
| `DEMO_STAGES` | `false` | Demo mode: serve each event stage from its own writable SQLite snapshot under `<data>/demo/`, flipped per visitor via the stage bar. For showing the ritual, not running one — see [Demo mode](demo-mode.md). |
| `WASM_TIME_LIMIT_MS` | `5000` | WASM scorer time budget |
| `WASM_MEMORY_LIMIT_MB` | `64` | WASM scorer memory ceiling |
| `GITHUB_EXPORT_REPO` | — | `owner/repo` for the export push |
| `GITHUB_TOKEN` | — | Publishing token for the organizer's export repository |
| `HACKRITUAL_GITHUB_TOKEN` | — | Optional read-only token for linked public repositories. Polling never uses the publishing token. |
| `GITHUB_EXPORT_BRANCH` | `gh-pages` | Target branch for the export push |

## Notes

- **Secrets** (`JWT_SECRET`, `ACCESS_KEY_SECRET`, `ADMIN_PASSWORD`, `GITHUB_TOKEN`) should be set as
  platform *secrets*, never committed. On Hugging Face Spaces, add them under
  Settings → Variables and Secrets as **Secrets**.
- **`UPLOAD_DIR` is served publicly** at `/uploads`. Startup refuses any
  configuration where `DB_PATH` lies inside `UPLOAD_DIR` — that would make the
  SQLite file and private data downloadable.
- **Rate limits** (when `ENABLE_RATE_LIMIT=true`): public 60/min per truncated IP,
  authenticated users 120/min, agents 60/min. `/api/health` is exempt.
- Inspect the resolved config (secrets masked) at runtime with
  `hackritual info` or `make info`.
