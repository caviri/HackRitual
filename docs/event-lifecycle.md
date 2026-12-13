# Event lifecycle

A deployment hosts one event. FastAPI checks its state and the current UTC
time when it accepts a change. Read `GET /api/event` for the state, the
`actions` booleans and the applicable windows. A form left open in a browser
cannot extend a deadline.

```text
DRAFT → OPEN → FROZEN → FINAL → ARCHIVED
         ↑        │
         └────────┘  explicit keeper confirmation
```

## What each state allows

| Operation | DRAFT | OPEN | FROZEN | FINAL | ARCHIVED |
|---|---|---|---|---|---|
| Public applications and self-registration | conditional | conditional | closed | closed | closed |
| Team changes and proposals | conditional | conditional | closed | closed | closed |
| Edit submission text, files or status | closed | conditional | closed | closed | closed |
| Score, override or rescore | closed | yes | yes | locked | locked |
| Cast a vote in an enabled, open category | no | no | eligible voters | no | no |
| Close or publish a category | no | no | keeper | keeper | no |
| Take a private recovery snapshot | keeper | keeper | keeper | keeper | keeper |
| Download the final recovery ZIP at `/api/export.zip` | no | no | no | keeper | keeper |

The public standings include only eligible final submissions with a current
scored verdict. Draft scores are provisional. On hand-in the service discards
the preview and, when automatic scoring is enabled, scores the sealed text and
attachments. A manual event can run without automatic scoring.

## Registration, capacity and time windows

- `registration_open` controls public applications and self-registration.
  Existing users can still sign in when intake closes. Keepers can approve an
  existing application or import a walk-in during DRAFT or OPEN. Exceptions
  to closed registration appear in the audit trail.
- The event capacity counts people. A team's size limit is independent.
  Zero means unlimited. The waiting list uses arrival order. See
  [roster operations](admin-guide.md#4-monitor-during-the-event).
- Bind `register`, `teams`, `propose` or `submit` to a phase to narrow its
  hours. A start is inclusive and an end is exclusive. No binding means the
  lifecycle and manual settings decide.
- Set `AUTO_TRANSITIONS=true` to open at the configured start and freeze at
  the end. The write checks enforce the closing instant even between scheduler
  ticks. Manual events stay open until a keeper changes the state, subject to
  any shorter phase deadlines. Dates are stored as UTC instants.
- To extend a bound window, send `POST /api/admin/event/extend` with
  `action`, `until` and a reason. The extension must end in the future,
  later than the current deadline. It cannot pass an automatic freeze.
  The public timeline shows the revised time. The reason stays in the
  keeper audit trail.

## Changing state

Use the keeper console or `POST /api/admin/event/state`. For example, freeze
the event with `{"state":"FROZEN","reason":"Deadline reached"}`.

1. **DRAFT → OPEN** locks the leaderboard mode. Choose `best` or `latest`
   before opening. Each participant has at most one ranked entry.
2. **OPEN → FROZEN** closes editing, uploads, hand-in and withdrawal. Resolve
   outstanding jobs, correct verdicts and run any optional ballots. A closed
   write returns HTTP 409 without changing the saved work.
3. **FROZEN → OPEN** requires `{"state":"OPEN","confirm":true}`. Review
   deadlines and automatic freezing first. Reopening the state alone does
   not extend an expired phase.
4. **FROZEN → FINAL** requires the scoring queue to drain. A queued or running
   scoring job blocks publication. Check `GET /api/admin/queue/status` and
   inspect failed work before committing to the result.
5. **FINAL → ARCHIVED** seals the event. Publish any intended award winners
   first. Scores remain locked in both states, including changes attempted
   by a late worker. There is no operation to undo FINAL.

## Re-scoring

During OPEN or FROZEN, a keeper can rescore a single submission through
`POST /api/admin/submissions/{id}/rescore` or queue a batch with
`POST /api/admin/scoring/rescore-all`. Re-scoring with the same scorer
version replaces that verdict. A different scorer version produces a new
verdict. The most recent verdict determines eligibility and score. Review
the standings and the [backup procedure](backup.md) before locking results.
