# Deployment Guide

HackRitual is designed to be deployed in minutes with a single Docker container.

---

## Option A — Hugging Face Spaces (recommended)

HF Spaces provides a free Docker runtime with optional persistent storage.

### Steps

1. **Create a new Space**
   - Go to huggingface.co → New Space
   - SDK: **Docker**
   - Hardware: CPU Basic (free tier) is sufficient for ~100 participants

2. **Enable Persistent Storage** *(strongly recommended)*
   - Space Settings → Persistent storage → Enable
   - This mounts a volume at `/data`
   - Without it, all data is lost on each restart

3. **Set environment variables** (Space Settings → Repository secrets / Variables)

   ```
   APP_BASE_URL        = https://<your-space>.hf.space
   JWT_SECRET          = <generate: python3 -c "import secrets; print(secrets.token_hex(32))">
   ACCESS_KEY_SECRET   = <independent random secret, at least 32 characters>
   ADMIN_SEED_EMAILS   = you@example.com
   ADMIN_PASSWORD      = <the primary admin's login password>
   EVENT_ID            = my-hackathon-2026
   EVENT_TITLE         = My Hackathon 2026
   EVENT_TYPE          = hackathon
   EVENT_START         = 2026-04-01T09:00:00+02:00
   EVENT_END           = 2026-04-02T17:00:00+02:00
   ```

4. **Deploy**
   - Push the repository to your HF Space (the `.github/workflows/sync-to-hf.yml`
     action mirrors GitHub → HF on every push to `main`)
   - HF builds the `Dockerfile` at the repo root. The sync workflow stages it
     there from `tools/image/docker/Dockerfile`; the README frontmatter
     (`sdk: docker`, `app_port: 7860`) tells HF how to run it
   - Port `7860` is exposed automatically

5. **Verify**
   ```
   curl https://<your-space>.hf.space/api/health
   ```
   Expected:
   ```json
   {
     "status": "ok",
     "persistent_storage": true,
     "db_ok": true,
     "event_state": "DRAFT"
   }
   ```

6. **Admin login**
   - Visit `https://<your-space>.hf.space/signin/` and use `ADMIN_PASSWORD`.
   - The first seed account is restored from that value on every startup.
   - Keep a separate copy of `ACCESS_KEY_SECRET` and test [recovery](backup.md).

---

## Option B — Local Docker

```bash
# 1. Clone the repo
git clone <repo-url>
cd HackRitual

# 2. Configure environment
cp .env.example .env
# Edit .env with your values

# 3. Create local data directory
mkdir -p data

# 4. Build and run
docker build -f tools/image/docker/Dockerfile -t hackritual .
docker run -p 7860:7860 \
  --env-file .env \
  -v $(pwd)/data:/data \
  hackritual

# 5. Verify
curl http://localhost:7860/api/health
```

---

## Option C — docker-compose (local development)

```bash
cp .env.example .env
# Edit .env

docker compose -f tools/image/docker/docker-compose.yml up --build
```

Compose mounts `src/backend`. Restart the app after backend changes.
The [development setup](development.md) also supports a frontend server with hot reload.

---

## Option D — Run without Docker

Follow [local development](development.md) for a native setup with the locked
dependencies, the root environment file and a fresh migration. For an existing
event, read the [migration notes](configuration.md) and take a private backup
before starting the new version.

---

## Startup Sequence

```
entrypoint.sh
  │
  ├─ mkdir -p /data/uploads
  │
  ├─ Check /proc/mounts for /data persistence
  │    └─ If tmpfs → log WARNING (ephemeral)
  │
  ├─ cd /app/backend ; export PYTHONPATH=/app/backend
  │
  ├─ alembic --config alembic.ini upgrade head
  │    ├─ Creates app.db if not exists
  │    └─ Applies any pending migrations
  │
  └─ uvicorn app.main:app --port 7860
       │
       └─ lifespan startup
            ├─ Logging configured (JSON → stdout)
            ├─ Settings loaded and validated
            └─ (Step 02+) DB engine initialised, WAL mode set
```

---

## Health Check

```
GET /api/health
```

| Field | Description |
|-------|-------------|
| `status` | `"ok"` if server is running |
| `version` | App version |
| `event_id` | Configured event ID |
| `event_state` | Current ritual state |
| `persistent_storage` | `true` if `/data` is a non-tmpfs mount |
| `db_ok` | `true` if SQLite responds to a query |

If `persistent_storage: false`, data will be lost on restart.
Set up persistent storage before opening the event to participants.

---

## Teardown

After the event is `ARCHIVED`:

1. Download or push the export bundle (`POST /api/admin/export`)
2. Verify the export is complete
3. Remove the HF Space (or stop the container)

The export bundle is a self-contained JSON archive — no server needed to read it.

---

## Environment Variable Reference

See `.env.example` for the full annotated list.

| Variable | Required | Default | Notes |
|----------|----------|---------|-------|
| `APP_BASE_URL` | Yes | — | Public URL; CORS + secure-cookie detection |
| `JWT_SECRET` | Yes | — | Must be stable; rotate = all sessions invalidated |
| `ADMIN_SEED_EMAILS` | Yes | — | Comma-separated admin emails; first = primary admin |
| `ACCESS_KEY_SECRET` | Recommended | generated beside the database | Preserve separately for sign-in after a restore |
| `ADMIN_PASSWORD` | Yes | — | Primary admin's login password (re-synced each boot) |
| `EVENT_ID` | Yes | — | Unique slug (used in export filenames) |
| `EVENT_TITLE` | Yes | — | Human-readable name |
| `EVENT_START/END` | Yes | — | ISO 8601 datetimes |
| `DB_PATH` | No | `/data/app.db` | SQLite file location |
| `UPLOAD_DIR` | No | `/data/uploads` | File upload root |
| `LOG_LEVEL` | No | `INFO` | DEBUG/INFO/WARNING/ERROR/CRITICAL |
| `GITHUB_EXPORT_REPO` | No | — | `owner/repo` for optional export push |
| `GITHUB_TOKEN` | No | — | PAT with repo write access |
