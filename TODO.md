# HackRitual event readiness

The checked items below have been implemented and exercised with synthetic
events. The open items require a decision or a rehearsal for the actual
deployment.

## Before the next event

- [ ] **Preserve the old event before upgrading.** Stop writes, take a protected
  copy of SQLite and both file trees, and back up the login verifier secret
  separately. The readable-key migration is irreversible. Rehearse on a copy
  using the [recovery guide](docs/backup.md).
- [ ] **Choose the intake and publishing rules.** Set event and team capacities,
  confirm the organizer address, review publication choices, and choose
  `best` or `latest` before opening. If awards are enabled, verify the jury
  and decide when to announce the winners. See the [keeper guide](docs/admin-guide.md).
- [ ] **Rehearse at venue scale.** Use the expected number of simultaneous
  participants on the venue network. Check the busiest minute for rate limits,
  SQLite contention and available storage. The automated network check covers
  30 synthetic visitors behind a single address.
- [ ] **Assign recovery and retention duties.** Decide who moves a verified,
  protected copy off the event volume, how often to do it, and when to remove
  old exports and recovery copies. Scheduled snapshots rotate locally.

## P0 · Protect the live event

- [x] **01 · Confirm only saved work.** Live forms require server receipts,
  preserve input on failure and retry with the same request key while mounted.
  [The full journey](src/frontend/tests/journey.spec.ts) drops a committed
  application response and verifies a single application after retry.
- [x] **02 · Enforce the registration switch.** Public applications and
  self-registration follow the same window. Existing users keep sign-in
  access. Keepers can record walk-ins while gathering is allowed.
  [Registration checks](src/backend/tests/test_live_event.py)
- [x] **03 · Enforce deadlines and permissions on every submission change.**
  New versions, edits, files, status changes, withdrawal and agent writes
  recheck the event. Changes to eligibility also apply to existing drafts.
  [Shared submission rules](src/backend/app/services/submissions.py)
- [x] **04 · Judge the version actually handed in.** Draft verdicts are
  provisional. Automatic scoring runs on sealed content and attachments.
  Pending jobs block FINAL. The home page, standings, showcase and static
  archive identify the ranked project. [Scoring checks](src/backend/tests/test_scoring.py)
- [x] **05 · Separate publication from private records.** Personal names and
  portraits require separate choices. Public archives omit contact data,
  private evidence, draft work, manual notes and raw audit metadata. Public
  repository activity omits author details. Only public exports can be
  published. [Publication checks](src/backend/tests/test_publication.py)
- [x] **06 · Show access keys once.** Migrate old keys to keyed verifiers.
  Only issuance and replacement show a new credential. Existing logins,
  replacement and primary admin recovery are covered by
  [access key checks](src/backend/tests/test_access_keys.py).
- [x] **07 · Separate private files from public images.** Private evidence and
  originals stay outside the static mount. Uploads enforce limits and disk
  reserves. [Storage checks](src/backend/tests/test_storage.py)
- [x] **08 · Use live state and absolute deadlines.** Refresh the dashboard,
  home page and forms after changes. Represent instants in UTC and distinguish
  manual closure from an automatic freeze. [Browser checks](src/frontend/tests/live-event.spec.ts)

## P1 · Run and verify the event

- [x] **09 · Choose an identity.** Teammates join by invitation, choose their
  team or solo entry and share drafts. The [browser journey](src/frontend/tests/journey.spec.ts)
  follows a desktop captain and a mobile teammate through publication.
- [x] **10 · Serialize submissions.** One write transaction checks membership,
  allocates the version, enforces the cap and records the receipt. Concurrent
  offers and retries are covered by [live event tests](src/backend/tests/test_live_event.py).
- [x] **11 · Search the full roster.** Use server totals, distinguish people,
  teams and agents, and find missing hand-ins beyond record 100.
  [Roster checks](src/backend/tests/test_roster.py)
- [x] **12 · Restore during the event.** Manual and scheduled snapshots include
  SQLite, private files, public images and the active scorer. A separate
  container restored a downloaded snapshot and verified checksums, sign-in,
  file permissions and the recorded result. [Recovery guide](docs/backup.md)
- [x] **13 · Share one network.** Public reads and writes use separate budgets.
  Failed sign-in throttling remains independent. [Network checks](src/backend/tests/test_rate_limit.py)
- [x] **14 · Give new pages stable URLs.** A reusable [page shell](src/frontend/src/app/pages/page.tsx)
  reads new slugs without rebuilding. Renaming keeps links working and hiding
  a page closes both URL and API access.
- [x] **15 · Make clean installs runnable.** Correct the root commands, CLI
  packaging, dependencies and scaffold fixtures. The [test workflow](.github/workflows/checks.yml)
  builds the site and rehearses the production image with a real worker.
- [x] **16 · Check migrations and the API contract.** Verify fresh and populated
  upgrades against ORM metadata. Regenerate the contract with `make api-docs`.
  [Migration checks](src/backend/tests/test_schema_parity.py)
- [x] **17 · Exercise the built site.** The [isolated runner](tools/tests/run_journeys.py)
  tests application, approval, sign-in, failure recovery, mobile navigation,
  team submission, scoring and publication. The [gallery](src/frontend/tests/screenshots.spec.ts)
  checks routes, themes, stages and browser errors before capturing images.

## P2 · Optional event formats

- [x] **18 · Configurable applications.** Typed questions, skills, ranked
  interests and publication choices are preserved with the original answers.
  [Form tests](src/backend/tests/test_application_questions.py)
- [x] **19 · Capacity and day-of changes.** Enforce event and team limits.
  Promote in waiting order, move members and transfer captaincy. Test
  simultaneous requests for the last place. [Roster tests](src/backend/tests/test_roster.py)
- [x] **20 · Independent activity windows.** Bind actions to phases, extend
  one deadline with a private reason, and keep registration independent.
  [Window tests](src/backend/tests/test_action_windows.py)
- [x] **21 · Jury and audience awards.** Optional ballots exclude own-team
  votes. Voters can revise a single vote per category. Closing and publishing
  are separate, and tied leaders share the award. [Award tests](src/backend/tests/test_awards.py)
- [x] **22 · Reusable event presets.** Preview and apply validated DRAFT
  presets for pages, theme, copy, contact information and feature choices.
  Preserve local edits on reapplication. [Preset guide](docs/configuration.md#draft-event-presets)

## Agent participation and exports

- [x] Install [four Claude Code skills](plugins/hackritual/skills) from the
  marketplace, operate a synthetic event and submit under a team identity.
  [Plugin tests](src/backend/tests/test_claude_plugin.py)
- [x] Check [WebMCP](src/frontend/tests/webmcp.spec.ts) in both browser
  interfaces and [stdio MCP](src/backend/tests/test_agent_mcp.py) over a real
  subprocess. Reject stale reviews after edits or evidence changes.
- [x] Preview and download audience-specific exports. Check that a public
  archive opens offline and excludes private evidence.
  [Export checks](src/frontend/tests/exports.spec.ts)

## Review baseline

Checked the application at `83d3e89` on 2026-12-13 with temporary SQLite
databases and synthetic participants. The frontend static build and fresh
Alembic upgrade succeeded.
With the container's Python requirements and test dependencies, 449 tests passed
and five scaffold tests failed. The migrated database allowed a null
`submissions.project_id` while the model required it. The running API exposed
132 operations and the checked-in snapshot contained 120.
