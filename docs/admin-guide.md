# Admin Guide

Use the keeper console or the API to run the event. Deployment, key recovery
and restoring a backup also require access to the server.

## 1. First login

Set `ADMIN_SEED_EMAILS` and `ADMIN_PASSWORD` before first boot. Sign in at
`/signin/` with the value of `ADMIN_PASSWORD` — the password alone identifies
you. The first seed email is the primary admin; its password is re-synced from
the env var on every restart, so changing `ADMIN_PASSWORD` and restarting always
restores access.

Verify the instance: `GET /api/health` should return `{"status":"ok"}` and
`db_ok: true`. In production also confirm `persistent_storage: true`.

## 2. Prepare the event (state: DRAFT)

The event starts in **DRAFT**. Configure the rules:

- `PATCH /api/admin/event/config` — submission limits, `leaderboard_mode`
  (`best`/`latest`), `agent_policy` (`allowed`/`forbidden`), `auto_score`, tracks.
- `GET /api/event` — confirm the configuration.
- (Optional) `POST /api/admin/scoring/upload-wasm` — upload a custom WASM scorer;
  `GET /api/admin/scoring/info` shows the active scorer.

`leaderboard_mode` locks once the event is OPEN. Choose the rule, check the
[activity windows](event-lifecycle.md#registration-capacity-and-time-windows),
and make a [recovery snapshot](backup.md). Save the access secret separately.

## 3. Open the gates (DRAFT → OPEN)

```
POST /api/admin/event/state  {"state": "OPEN", "reason": "Opening submissions"}
```

Check `GET /api/event` before sharing the link. The `actions` field shows what
is open now. Setting an activity deadline cannot open another activity.

## 3b. Admit participants

Organizers deliver credentials manually. To set the event's greeting and
email subject, apply a [draft event preset](configuration.md#draft-event-presets).

**Prepare the form.** In `/admin/applications/`, expand **Application
questions**. Use **Add question** to choose short text, long text, a number,
yes or no, a single choice or multiple choices. Write each choice on its own
line. Mark any required questions and select **Save questions**. You can change
the form during DRAFT and OPEN. Removing all questions restores the short form.

**Preferences and privacy.** Applicants can add skills and rank up to ten
project interests, first choice first. Profile and portrait publication are
separate opt-ins. Both start private. The saved application records the
choices at filing, even if the participant changes them later.

**Review and export.** The review list shows the original prompts and
answers. **Export applications** downloads a private JSON file of every
application, including rejected petitions and contact details. Keep this
file with the organizers. It contains no issued access keys.

**One by one (the public form).** Visitors petition at `/apply/` (name, email,
optional team and project interest). Review the queue at `/admin/applications/`.
Approving a petition creates the user and shows a fresh access password
(`word-word-NNNN`) in **Deliver access keys**. Choose **copy message** for a
note with the key and sign-in link or **mailto** to open it in your mail client.
At capacity, approved applicants receive a key to check their waiting-list
status. Their message makes clear that they are still waiting. Deliver the key
before hiding it, refreshing or leaving the page.

**In bulk (CSV).** On the same page, upload a CSV with header
`name,email,team,project` (team/project optional). Every new, valid row becomes
an approved user with a password. Matching team names group people while team
changes are open and places remain. The first member becomes captain. Check
the notes in **Deliver access keys** for waitlisted people, full teams and
closed team changes. Duplicates and invalid rows appear in the import report.
During DRAFT and OPEN, approvals and imports while public registration is
closed are recorded as keeper exceptions.

**Lost passwords.** Open **Approved** and choose **reforge key**, or call
`POST /api/admin/users/{id}/regenerate-password`. The previous key stops
working immediately. Keys never appear in subsequent user or application
lists. See [Access keys and recovery](configuration.md#access-keys-and-recovery)
for the first keeper and restoring an event.

## 3c. Demo stages (optional)

> The stage bar is a **demo instrument, not an event control**. It exists to
> jump among versions of the rite — DRAFT before the gates, ARCHIVED after the
> seal — and only appears when `DEMO_STAGES=true` (or when no backend is
> reachable at all). It never advances a real event, and on a live
> single-database deployment it stays hidden.

With `DEMO_STAGES=true`, the instance carries five sandbox databases — one per
state, under `<data>/demo/` — each pre-seeded to look the way the ritual looks
at that hour. Visitors flip stages freely (a `demo_stage` cookie routes their
requests); the **✕ live** chip returns them to the real event. Sandboxes are
writable; `POST /api/admin/demo/rebuild` razes and regrows all five.

The full tour — per-stage scenes, the demo cast's keys, what sandboxes refuse
to do — lives in [Demo mode](demo-mode.md).

## 4. Monitor during the event

At `/admin/roster/`, search for an applicant, team or agent. Review confirmed
people and waiting-list totals separately. Filter for teams without a final
entry before the deadline. A keeper can move members, transfer captaincy,
mark departures and promote waiting people in queue order. A keeper account
alone uses no attendee seat. Set event and team limits independently, or use
zero for unlimited capacity.

Check the age of the most recent snapshot in the keeper console. Download
a copy to protected storage outside the event volume.

- `GET /api/admin/dashboard` — live counts, event state, recent audit.
- `GET /api/admin/metrics` — daily aggregate statistics.
- `GET /api/admin/queue/status` — task queue health (scoring/export/push).
- `GET /api/admin/scoring/status` — scorer info + score distribution.
- `GET /api/admin/audit` — the full audit trail (filterable).

## 5. Handle incidents

- **Disable/ban a participant:** `PATCH /api/admin/participants/{id}/status`.
- **Moderate a submission:** `PATCH /api/admin/submissions/{id}/status` (withdraw/DQ).
- **Revoke an agent key:** `POST /api/admin/agents/{id}/revoke`.
- **Block an abusive network (temporary):** `POST /api/admin/abuse/block-ip`.
- **Re-score** one submission (`POST /api/admin/submissions/{id}/rescore`) or all
  (`POST /api/admin/scoring/rescore-all`, queued).

## 6. Freeze and finalize

Before freezing, check that participants have sealed the intended versions.
An uploaded draft alone does not count. Only approved team members or the
submitting individual and keepers can retrieve private evidence. Participants
can mark images as public, which makes their processed URLs visible immediately.

```
POST /api/admin/event/state  {"state": "FROZEN", "reason": "Deadline reached"}
```

FROZEN closes submissions and lets scoring finish. Review failed jobs.
A queued or running scoring job blocks FINAL. For more editing time, reopen
with `{"state":"OPEN","confirm":true}` and check the relevant phase deadline.

### Optional awards

Awards are off by default. At `/admin/awards/`, define a jury category with
named judges or an audience category for active attendees. Open voting while
FROZEN. Eligible voters visit `/awards/`. Each account has one vote per
category and can change it until closure. Own-team entries are excluded.
Close the ballot to see the tally, then publish separately. Tied leaders
share the award. Complete publication before archiving. Award votes never
change automatic scores.

When the verdict stands, lock the results with the following request.

```
POST /api/admin/event/state  {"state": "FINAL", "reason": "Results final"}
```

## 7. Export and archive

Open **Event exports** in the admin console (`/admin/#exports`). Choose the
copy that fits its audience.

- **Showcase.** Preview the public page, save a single offline HTML file,
  or save JSON. The showcase follows current publication choices and only
  includes jury and audience awards after publication.
- **Public ZIP.** Select **Preview public ZIP** to check record counts and
  the approximate size before compression. Choose **Create public ZIP**,
  then download it, unzip and open `index.html`. The other files contain
  structured JSON. Only selected action names and times are shared if you
  include the activity log.
- **Private ZIP.** Use this for internal analysis. It can contain contact
  details, drafts and file metadata. The optional log adds account IDs and
  raw audit details. Protect the downloaded ZIP and restrict access.
- **Private final record.** In FINAL and ARCHIVED this separate option
  contains SQLite, uploaded files, scoring modules, the audit log and
  showcase files. For an offline restore, use [recovery snapshots](backup.md).

Changing the audience or log choice clears the preview and download link.
Changing the audience also switches the activity log off.
Creating a ZIP reads the current event again. Download it before the server
restarts. Stored copies remain under `exports/` beside the database until
the keeper removes them under the event's retention policy.

### Export API

Use `GET /api/export/showcase.html?dl=1` or `GET /api/export/showcase.json`
for the public files. A keeper can request
`GET /api/admin/export/preview?redaction_mode=public&include_audit=false`.
Send the same options to `POST /api/admin/export` and follow the returned
`download_url` with the keeper session. The console starts with the log off.
API clients should set `include_audit` explicitly because it defaults to true.

Only an explicit `POST /api/admin/export/{id}/push-github` queues publication
of a public export. Configure `GITHUB_EXPORT_REPO` and `GITHUB_TOKEN` first
and check `GET /api/admin/export/{id}/push-status` for completion.

Archive the event separately when ready.

```
POST /api/admin/event/state  {"state": "ARCHIVED", "reason": "Sealed"}
```

## 8. Retain the right copies

The public archive is suitable for sharing. A private snapshot is needed to
restore sign-ins, files, verdicts and the active scorer. Test a recovery
before retiring a volume and keep the access secret outside that volume.
See [recovering an event](backup.md).

| Structured export | Account emails and private records | Use |
|---|---|---|
| `public` | Omitted. Audit entries contain selected action names and times only. | Publication and optional GitHub Pages push |
| `private` or `full` | May contain contact details, drafts and raw audit metadata. | Organizer download only |

Review public text before publishing. A display name or portrait is shared
only when its owner opts in. Team names, project titles and final entry text
are public content. Already downloaded copies cannot reflect later changes.
