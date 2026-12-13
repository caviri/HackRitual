# Architecture

## Overview

HackRitual runs as a **single Docker container** exposing one HTTP endpoint that serves both the REST API and the Next.js frontend (as a static build). There are no sidecars, no external databases, and no message brokers — everything is self-contained.

---

## Container Layout

```
┌─────────────────────────────────────────────────────────┐
│                   Docker Container                       │
│                                                          │
│  ┌─────────────────────────────────────────────────┐    │
│  │              uvicorn  (port 7860)                │    │
│  │                                                  │    │
│  │  ┌────────────────┐   ┌───────────────────────┐ │    │
│  │  │  FastAPI app   │   │  Static file mount    │ │    │
│  │  │  /api/*        │   │  / (Next.js export)   │ │    │
│  │  └───────┬────────┘   └───────────────────────┘ │    │
│  │          │                                       │    │
│  │  ┌───────▼────────┐   ┌───────────────────────┐ │    │
│  │  │  Routers       │   │  Background tasks     │ │    │
│  │  │  /api/health   │   │  (email, scoring)     │ │    │
│  │  │  /api/auth     │   │  SQLite task queue    │ │    │
│  │  │  /api/event    │   └───────────────────────┘ │    │
│  │  │  /api/...      │                              │    │
│  │  └───────┬────────┘                              │    │
│  │          │                                       │    │
│  │  ┌───────▼────────┐                              │    │
│  │  │  SQLAlchemy    │                              │    │
│  │  │  (sync + WAL)  │                              │    │
│  │  └───────┬────────┘                              │    │
│  └──────────┼──────────────────────────────────────┘    │
│             │                                            │
│  ┌──────────▼──────────────────────────────────────┐    │
│  │  /data  (persistent volume or ephemeral tmpfs)   │    │
│  │    app.db         ← SQLite WAL                   │    │
│  │    uploads/       ← public images                │    │
│  │    private/       ← evidence and originals       │    │
│  │    scoring/       ← scoring modules              │    │
│  │    backups/       ← private recovery archives    │    │
│  └─────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────┘
```

---

## Request flow

1. A participant applies with `POST /api/applications`. After approval, they
   sign in at `POST /api/auth/login` with the access key shown upon issuance.
   The server returns a session cookie. An [agent](agent-guide.md) uses its
   own API key.
2. A participant or team creates a draft at `POST /api/submissions`. Agents
   use `POST /api/agent/submissions`. A shared write transaction checks the
   event window, identity, project and submission cap before allocating a
   version and saving the request receipt. Clients can retry a lost response
   by reusing the same `Idempotency-Key` and request body.
3. Editors add evidence at `POST /api/submissions/{id}/files`. They seal the
   version with `PATCH /api/submissions/{id}` and `{"status":"final"}`.
   The server discards draft scores and runs automatic scoring on the sealed
   content when enabled. Keepers can also queue rescoring.
4. `GET /api/leaderboard` ranks one eligible final entry per participant
   using the event's best or latest rule. The public site and public export
   use the same selection. Only server scores count. Pending scoring jobs
   block the transition to FINAL.

See the [event lifecycle](event-lifecycle.md) and [API reference](api-reference.md)
for the available actions and request formats.

## Code and build

| Path | Responsibility |
| --- | --- |
| `src/backend/app/main.py` | FastAPI lifespan, middleware, route registration and static mounts |
| `src/backend/app/routers/` | HTTP authentication, authorization and responses |
| `src/backend/app/services/` | Event rules, submissions, scoring, ranking, publication, workers and backups |
| `src/backend/app/database.py` | SQLite connections, session handling and demo database selection |
| `src/backend/alembic/` | Migrations run before the server accepts requests |
| `src/frontend/` | Participant and keeper pages built with Next.js |
| `tools/image/docker/` | Container builds, entrypoint and Compose services |

The build uses Node 20 and pnpm with the frozen lockfile to export the
frontend. The production stage installs Python 3.11 requirements with uv,
copies the backend into `/app/backend` and the static export into `/app/static`.
The entrypoint upgrades the schema and starts one non-root Uvicorn process
on port 7860. Keep a single worker per event database.

SQLite uses write-ahead logging, foreign keys and a five-second busy timeout.
The optional background worker runs inside the application. With demo stages
enabled, request middleware can select a separate stage database. Background
work uses the primary database.

## Persistence and publication

Mount durable storage at `/data` for live events. The health endpoint reports
whether the app detects persistent storage. A restart on ephemeral storage
can lose the database and every file on that volume.

Only processed public images are served from `/uploads/`. Originals and
submission evidence require an authorized request. Public archives omit
private evidence and use publication preferences for names and portraits.

A [recovery snapshot](backup.md) includes SQLite, both file trees and the
scoring modules. Keep a protected copy off the event volume together with
a record of the deployment settings. Store the access-key secret separately.
A public export cannot restore a running event.
