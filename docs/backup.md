# Recovering an event

A recovery ZIP is private. It contains the event database, account verifiers,
audit records, submissions, private attachments, portrait originals, public
images and scoring modules. Keep the ZIP on encrypted storage with access
limited to the event keepers. It is unencrypted and its checksums detect
corruption. Restore only archives from a trusted source.

## Before opening registration

Keep `DB_PATH` (default `/data/app.db`), `UPLOAD_DIR` (`/data/uploads`),
`PRIVATE_UPLOAD_DIR` and `BACKUP_DIR` separate. The last two default to
`private/` and `backups/` beside the database. The scorer lives in
`scoring/` there too. Only processed PNGs are served under `/uploads/`.
On upgrade, startup moves legacy attachments and originals into private
storage. If two copies have different hashes it stops and preserves both.
Reconcile those copies before restarting.

Record the event ID, image version and deployment settings separately.
**Keep a separate secure copy of `ACCESS_KEY_SECRET`.** If the deployment
generated a secret, preserve the file `<DB_PATH>.access-secret`. Losing that
secret breaks existing sign-ins. Neither the secret nor environment files
are included in snapshots.

With `ENABLE_WORKER=true` and `DEMO_STAGES=false`, the server checks once
a minute for a due backup during DRAFT, OPEN and FROZEN, starting at boot.
`BACKUP_INTERVAL_MINUTES` defaults to 60. Set it to 0 to disable the schedule.
`BACKUP_RETENTION` defaults to six completed snapshots per event. A verified
replacement lands before older snapshots rotate. Budget room for one more
full archive, a temporary SQLite copy and `STORAGE_RESERVE_BYTES` (64 MiB by
default). Increase the reserve for larger events. A 507 means the write
would consume the reserve or the volume is full.

## Take a copy off the event volume

Use an admin session on the primary event. A manual snapshot works in any
state. In the admin console, open **Recovery snapshots**, select **Create
snapshot** and then **Download latest**. Copy the ZIP to a separate volume.
The corresponding API call is `POST /api/admin/backups`. It returns a
`download_url` for the verified ZIP.
Use `GET /api/admin/backups` to check `age_seconds` and previous downloads.
A null age means no snapshot has completed. If a backup is overdue, check the
worker logs, disk space and missing file references before retrying. A 409
can mean another backup is running or a demo stage is selected.

## Rehearse recovery

1. Use an isolated, stopped instance of the same image. Mount the off-volume
   archive read-only and choose a new or empty directory on a writable volume.
   From `/app/backend`, run
   `python -m app.cli restore /copy/event.zip /data/recovered`.
   A local CLI installation also accepts
   `hackritual restore /copy/event.zip /data/recovered`. Recovery checks
   the complete inventory, SHA-256 hashes, SQLite integrity, foreign keys,
   referenced submission files, portraits and the active WASM scorer before
   publishing the directory. A showcase or export ZIP has a different format.
2. Set `DB_PATH=/data/recovered/app.db`, `UPLOAD_DIR=/data/recovered/uploads`
   and `PRIVATE_UPLOAD_DIR=/data/recovered/private`. Use a separate backup
   directory for the rehearsal. Restore the original event ID and secret
   settings. For a file-based secret, restore it as
   `/data/recovered/app.db.access-secret` with owner-only access before startup.
3. Start that isolated instance with workers and automatic transitions disabled.
   Sign in with a known participant key, check a public image, and download
   an attachment as its owner. Compare its SHA-256 to the receipt. Confirm
   anonymous access fails. Compare a known final score and the active scorer
   version to the source.
4. Keep the original volume intact until the checks pass. For an actual
   recovery, stop the old writer, enable the intended worker and clock settings
   on the recovered instance, then take another off-volume copy.

The isolated rehearsal runs in `src/backend/tests/test_backups.py`.
