'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { PageHeader } from '../../components/page-header';
import { BackupPanel } from '../../components/backup-panel';
import { DitheredImage } from '../../components/dithered-image';
import {
  IMAGE_EFFECTS,
  ImageEffect,
  readSettings,
  writeSettings,
} from '../../lib/settings';
import { useEvent } from '../../lib/use-stage';
import { displayInstant, isoToLocal, localToIso } from '../../lib/time';
import { formError } from '../../components/event-form';
import { EventRules } from '../../components/event-rules';
import {
  api,
  STATIC_DEMO,
  type EventDTO,
  type EventState,
  type ProjectDTO,
  type SubmissionDTO,
  type TrackDTO,
  type PhaseDTO,
  type AdminRosterDTO,
  type AdminDashboardDTO,
  type AdminAuditEntryDTO,
} from '../../lib/api';

const STATE_TRANSITIONS: Record<
  string,
  { label: string; to: EventState; tone: 'primary' | 'warm' | 'accent' | 'danger' }[]
> = {
  DRAFT: [{ label: 'open the gates', to: 'OPEN', tone: 'primary' }],
  OPEN: [{ label: 'seal the forge', to: 'FROZEN', tone: 'warm' }],
  FROZEN: [
    { label: 'inscribe the verdict', to: 'FINAL', tone: 'accent' },
    { label: 'reopen the forge', to: 'OPEN', tone: 'danger' },
  ],
  FINAL: [{ label: 'seal the record', to: 'ARCHIVED', tone: 'primary' }],
  ARCHIVED: [],
};

export default function AdminPage() {
  const { event, stage, changed, refresh, can } = useEvent();
  const [effect, setEffect] = useState<ImageEffect>('dither');
  const [projects, setProjects] = useState<ProjectDTO[]>([]);
  const [counts, setCounts] = useState<AdminRosterDTO['totals']>();
  const [submissions, setSubmissions] = useState<SubmissionDTO[]>([]);
  const [tracks, setTracks] = useState<TrackDTO[]>([]);
  const [phases, setPhases] = useState<PhaseDTO[]>([]);
  const [busy, setBusy] = useState(false);
  const [flash, setFlash] = useState<string | null>(null);
  // Server-authoritative roll-ups (admin-only). null in demo / non-admin —
  // the page then falls back to the client-side counts below.
  const [dash, setDash] = useState<AdminDashboardDTO | null>(null);
  const [audit, setAudit] = useState<AdminAuditEntryDTO[]>([]);

  async function loadDashboard() {
    await Promise.all([
      api.projects().then(setProjects),
      api.adminRoster().then((r) => setCounts(r.totals)).catch(() => setCounts(undefined)),
      api.submissions().then(setSubmissions),
      api.tracks().then(setTracks),
      api.phases().then(setPhases),
      api.adminDashboard().then(setDash),
      api.adminAudit({ per_page: 8 }).then((p) => setAudit(p?.entries ?? [])),
    ]);
  }

  useEffect(() => {
    setEffect(readSettings().imageEffect);
    void loadDashboard();
  }, []);

  function chooseEffect(id: ImageEffect) {
    setEffect(id);
    writeSettings({ imageEffect: id });
  }

  async function doTransition(to: EventState) {
    if (!event || busy) return;
    const reopen = event.state === 'FROZEN' && to === 'OPEN';
    const question = reopen
      ? 'Reopen the forge? Participants can change submissions again within the event window.'
      : `Transition the event to ${to}?`;
    if (!confirm(question)) return;
    setBusy(true);
    setFlash(null);
    try {
      const res = await api.transitionState(to, undefined, reopen);
      if (res?.state !== to || res.id !== event.id) throw new Error('Invalid transition receipt');
      // The action flags belong to the previous state. Refresh them with the
      // event and fetch fresh roll-ups without letting metrics set the state.
      changed({ ...event, state: to, actions: undefined });
      setFlash(`The ritual moved to ${to}.`);
    } catch (error) {
      setFlash(formError(error));
    } finally {
      await Promise.all([refresh(), loadDashboard()]);
      setBusy(false);
    }
  }

  async function toggleRegistration() {
    if (!event || busy) return;
    const open = !event.config.registration_open;
    setBusy(true);
    setFlash(null);
    try {
      const updated = await api.updateEventConfig({ registration_open: open });
      if (updated?.config?.registration_open !== open) throw new Error('Invalid registration receipt');
      changed(updated);
      setFlash(open ? 'Registration enabled for its scheduled window.' : 'Registration closed. Existing keys still work.');
    } catch (error) {
      setFlash(formError(error));
      await refresh();
    } finally {
      await loadDashboard();
      setBusy(false);
    }
  }

  const stateLive = STATIC_DEMO ? stage.state : event?.state ?? (event === null ? 'unavailable' : 'loading');
  function onSaved(updated: EventDTO) {
    changed(updated);
    void loadDashboard();
  }
  const proposedCount = projects.filter((p) => p.status === 'proposed').length;
  const approvedCount = projects.filter((p) => p.status === 'approved').length;
  const finalSubs = submissions.filter((s) => s.status === 'final').length;
  const draftSubs = submissions.filter((s) => s.status === 'draft').length;

  // Prefer the server roll-up; fall back to client-side counts in demo mode.
  const m = dash?.metrics;
  const participantsCount = m?.participants_total ?? '—';
  const submissionsCount = m?.submissions_total ?? submissions.length;
  const agentsCount = m?.active_agents ?? counts?.agents;

  return (
    <>
      <PageHeader
        prompt="ritual.admin()"
        title="Admin console"
        subtitle="The keeper's view of the ritual. Move the state machine. Approve proposals. Mint agents."
        chip={event ? `ends ${displayInstant(event.end)}` : stateLive}
      />

      {/* ───── headline stats strip ───── */}
      <section className="border-b border-rule">
        <div className="mx-auto w-full max-w-6xl px-6 py-6 grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
          <Stat label="state" value={stateLive} tone="primary" />
          <Stat label="participants" value={String(participantsCount)} />
          <Stat label="waitlist" value={String(counts?.waiting ?? '—')} tone="warm" />
          <Stat label="projects" value={String(projects.length)} />
          <Stat
            label="proposed"
            value={String(proposedCount)}
            tone={proposedCount > 0 ? 'accent' : 'muted'}
          />
          <Stat
            label="submissions (final)"
            value={`${finalSubs} / ${submissionsCount}`}
          />
          {m && (
            <>
              <Stat label="subs today" value={String(m.submissions_today)} />
              <Stat
                label="scoring queue"
                value={String(m.scoring_queue_depth)}
                tone={m.scoring_queue_depth > 0 ? 'warm' : 'muted'}
              />
              <Stat label="active agents" value={String(agentsCount ?? '—')} tone="accent" />
            </>
          )}
        </div>
      </section>

      <section className="mx-auto w-full max-w-6xl px-6 py-12 grid gap-10 lg:grid-cols-[2fr_1fr]">
        {/* ───── MAIN ───── */}
        <div className="space-y-10">
          {/* state machine */}
          <article className="ascii-frame p-6">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
              the state machine
            </p>
            <p className="font-display italic text-2xl text-fg mb-2">
              The ritual is in {stateLive}.
            </p>
            <p className="text-fg-muted text-[0.95rem] leading-relaxed mb-6">
              The audit log records each change. A frozen event can reopen until the verdict is inscribed.
              {event?.auto_transitions && ' Automatic transitions are enabled. The end time is binding.'}
            </p>
            <div className="flex flex-wrap gap-3 items-center">
              {event === null && (
                <button className="btn" onClick={refresh}>Retry event</button>
              )}
              {(STATE_TRANSITIONS[stateLive] ?? []).length === 0 ? (
                <p className="font-mono text-[0.78rem] text-fg-muted">
                  ▒ no forward transitions available from this state
                </p>
              ) : (
                (STATE_TRANSITIONS[stateLive] ?? []).map((t) => (
                  <button
                    key={t.to}
                    type="button"
                    disabled={busy || !event}
                    onClick={() => doTransition(t.to)}
                    className={`btn ${t.tone === 'danger' ? '!border-danger !text-danger' : ''}`}
                  >
                    <span aria-hidden>▸</span>
                    {t.label}
                  </button>
                ))
              )}
            </div>
            {event && (
              <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-rule pt-5">
                <p className="font-mono text-[0.8rem]">
                  Registration is {can('register') ? 'open' : 'closed'}.
                    {event.config.registration_open && !can('register') && (stateLive === 'DRAFT' || stateLive === 'OPEN') &&
                      ' The switch is enabled outside its scheduled window.'}
                </p>
                {(stateLive === 'DRAFT' || stateLive === 'OPEN') && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={toggleRegistration}
                    className="btn btn-ghost"
                  >
                    {event.config.registration_open ? 'close registration' : 'open registration'}
                  </button>
                )}
              </div>
            )}
            {flash && (
              <p role="status" className="font-mono text-[0.78rem] text-warm mt-4">▸ {flash}</p>
            )}
          </article>

          {/* event identity */}
          <EventMetaCard event={event} busy={busy} setBusy={setBusy} onSaved={onSaved} />
          {event && (
            <EventRules event={event} phases={phases} busy={busy} setBusy={setBusy} onSaved={onSaved} />
          )}

          {/* awaiting your action */}
          <article>
            <h2 className="font-display italic text-2xl text-fg mb-4">
              Awaiting your action
            </h2>
            <ul className="grid gap-3 sm:grid-cols-2">
              <ActionCard
                title="review proposals"
                count={proposedCount}
                blurb="projects waiting to be approved or rejected"
                href="/admin/proposals/"
                tone={proposedCount > 0 ? 'accent' : 'muted'}
                glyph="◇"
              />
              <ActionCard
                title="agents"
                count={agentsCount ?? 0}
                blurb="mint API keys for autonomous participants"
                href="/admin/agents/"
                tone="primary"
                glyph="◆"
              />
              <ActionCard
                title="tracks"
                count={tracks.length}
                blurb="thematic groupings for projects"
                href="/admin/tracks/"
                glyph="▰"
              />
              <ActionCard
                title="phases"
                count={phases.length}
                blurb="temporal sub-phases within OPEN"
                href="/admin/phases/"
                glyph="▢"
              />
            </ul>
          </article>

          {/* image effect — live preview */}
          <article className="ascii-frame p-6">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-4">
              image rites · default treatment
            </p>
            <p className="font-display italic text-2xl text-fg mb-2">
              How uploads are pressed.
            </p>
            <p className="text-fg-muted text-[0.95rem] leading-relaxed mb-6">
              The default effect runs at upload time on the server. Two-tone
              dither for the lowest bandwidth and a terminal feel; ink-on-paper
              halftone for an archival look; or pass-through for raw uploads.
              Override per-upload in the profile / new-submission forms.
            </p>
            <div className="grid gap-4 md:grid-cols-3 mb-4">
              {IMAGE_EFFECTS.map((e) => {
                const active = e.id === effect;
                return (
                  <button
                    key={e.id}
                    type="button"
                    onClick={() => chooseEffect(e.id)}
                    aria-pressed={active}
                    className={`text-left border p-3 transition-colors ${
                      active ? 'border-primary' : 'border-rule hover:border-rule-bright'
                    }`}
                  >
                    <DitheredImage
                      seed={`admin-preview-${e.id}`}
                      variant="bloom"
                      alt={`${e.id} preview`}
                      effect={e.id}
                      className="aspect-[4/3] w-full mb-3"
                    />
                    <div className="flex items-center justify-between mb-1">
                      <span
                        className={`font-mono text-[0.85rem] ${active ? 'text-primary' : 'text-fg'}`}
                      >
                        {active && <span className="mr-1.5">▸</span>}
                        {e.label}
                      </span>
                    </div>
                    <p className="text-fg-muted text-[0.78rem] leading-snug">
                      {e.blurb}
                    </p>
                  </button>
                );
              })}
            </div>
          </article>
        </div>

        {/* ───── SIDEBAR ───── */}
        <aside className="space-y-6">
          <nav className="ascii-frame p-5">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
              admin paths
            </p>
            <ul className="space-y-2 font-mono text-[0.85rem]">
              <li>
                <Link href="/admin/proposals/" className="text-fg-muted hover:text-primary">
                  ▸ proposals
                  {proposedCount > 0 && (
                    <span className="text-accent ml-2">[{proposedCount}]</span>
                  )}
                </Link>
              </li>
              <li><Link href="/admin/roster/" className="text-fg-muted hover:text-primary">▸ roster and hand-ins</Link></li>
              <li><Link href="/admin/agents/" className="text-fg-muted hover:text-primary">▸ agents</Link></li>
              <li><Link href="/admin/tracks/" className="text-fg-muted hover:text-primary">▸ tracks</Link></li>
              <li><Link href="/admin/phases/" className="text-fg-muted hover:text-primary">▸ phases</Link></li>
              <li><Link href="/admin/pages/" className="text-fg-muted hover:text-primary">▸ content pages</Link></li>
            </ul>
          </nav>

          {audit.length > 0 && (
            <div className="ascii-frame p-5">
              <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
                recent audit
              </p>
              <ul className="space-y-2 font-mono text-[0.72rem]">
                {audit.map((a) => (
                  <li key={a.id} className="flex items-baseline gap-2">
                    <span className="text-primary shrink-0" aria-hidden>
                      ▸
                    </span>
                    <span className="text-fg truncate" title={a.action}>
                      {a.action}
                    </span>
                    <span className="text-fg-dim ml-auto shrink-0 tabular-nums">
                      {a.created_at
                        ? a.created_at.slice(5, 16).replace('T', ' ')
                        : '—'}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="ascii-frame p-5">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
              counts
            </p>
            <ul className="font-mono text-[0.82rem] space-y-2">
              <li><span className="text-fg-dim">confirmed people </span><span className="text-fg tabular-nums">{counts?.confirmed ?? '—'}</span></li>
              <li><span className="text-fg-dim">waiting people </span><span className="text-warm tabular-nums">{counts?.waiting ?? '—'}</span></li>
              <li><span className="text-fg-dim">teams     </span><span className="text-fg tabular-nums">{counts?.teams ?? '—'}</span></li>
              <li><span className="text-fg-dim">agents    </span><span className="text-accent tabular-nums">{counts?.agents ?? '—'}</span></li>
              <li><span className="text-fg-dim">proposed  </span><span className="text-fg tabular-nums">{proposedCount}</span></li>
              <li><span className="text-fg-dim">approved  </span><span className="text-fg tabular-nums">{approvedCount}</span></li>
              <li><span className="text-fg-dim">final subs</span><span className="text-primary tabular-nums">{finalSubs}</span></li>
              <li><span className="text-fg-dim">draft subs</span><span className="text-fg-muted tabular-nums">{draftSubs}</span></li>
            </ul>
          </div>

          <div className="ascii-frame p-5">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
              demo data
            </p>
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setFlash(null);
                try {
                  const counts = await api.seedDemoData();
                  setFlash(
                    `seeded · ${Object.entries(counts)
                      .filter(([, v]) => v > 0)
                      .map(([k, v]) => `${k.replace('_created', '')}=${v}`)
                      .join(' · ') || 'nothing new (already seeded)'}`,
                  );
                  await loadDashboard();
                } catch (err) {
                  setFlash(`seed failed: ${String(err)}`);
                } finally {
                  setBusy(false);
                }
              }}
              className="btn w-full justify-center mb-3"
            >
              ◆ seed demo data
            </button>
            <p className="font-mono text-[0.7rem] text-fg-dim leading-relaxed mb-3">
              idempotent — only adds what's missing. tracks · phases · pages ·
              participants · projects · submissions.
            </p>
          </div>

          {!STATIC_DEMO && <BackupPanel />}

          <div className="ascii-frame p-5">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
              showcase · public-safe
            </p>
            <p className="font-mono text-[0.7rem] text-fg-dim leading-relaxed mb-3">
              the digest. no emails, no IPs, no admin metadata. drop on a static
              site as a reminder.
            </p>
            <a
              href="/api/export/showcase.html"
              target="_blank"
              rel="noopener"
              className="btn w-full justify-center mb-2 !text-[0.72rem]"
            >
              ◆ preview / download showcase.html
            </a>
            <a
              href="/api/export/showcase.json"
              className="btn btn-ghost w-full justify-center !text-[0.72rem]"
            >
              ▰ download showcase.json
            </a>
          </div>

          {(stateLive === 'FINAL' || stateLive === 'ARCHIVED') && <div className="ascii-frame p-5">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
              private final export
            </p>
            <p className="font-mono text-[0.7rem] text-fg-dim leading-relaxed mb-3">
              SQLite snapshot · all uploads · audit log · showcase files · manifest
              with sha256s. one zip, available in FINAL/ARCHIVED.
            </p>
            <a
              href="/api/export.zip"
              className="btn btn-ghost w-full justify-center !text-[0.72rem]"
            >
              ⎘ download bundle.zip
            </a>
          </div>}
        </aside>
      </section>
    </>
  );
}

function EventMetaCard({
  event,
  onSaved,
  busy,
  setBusy,
}: {
  event: EventDTO | null | undefined;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onSaved: (e: EventDTO) => void;
}) {
  const [title, setTitle] = useState('');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    if (!event) return;
    setTitle(event.title);
    setStart(isoToLocal(event.start));
    setEnd(isoToLocal(event.end));
  }, [event?.id, event?.title, event?.start, event?.end]);

  async function save(ev: React.FormEvent) {
    ev.preventDefault();
    if (!event || busy) return;
    setBusy(true);
    setNote(null);
    try {
      const updated = await api.updateEventMeta({
        title: title.trim(),
        start: start === isoToLocal(event.start) ? undefined : localToIso(start) ?? undefined,
        end: end === isoToLocal(event.end) ? undefined : localToIso(end) ?? undefined,
      });
      if (updated?.id !== event.id || !updated.start || !updated.end) throw new Error('Invalid event receipt');
      onSaved(updated);
      setNote('inscribed.');
    } catch (err) {
      setNote(formError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="ascii-frame p-6">
      <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
        event identity
      </p>
      <p className="font-display italic text-2xl text-fg mb-2">
        Name the rite, set its window.
      </p>
      <p className="text-fg-muted text-[0.95rem] leading-relaxed mb-6">
        The env vars only seed these on first boot — from here on, this card
        owns the title and dates shown across the site (and used by
        auto-transitions, if enabled). Times use your browser’s local zone{event ? ` (${Intl.DateTimeFormat().resolvedOptions().timeZone})` : ''}.
      </p>
      <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
        <label className="block sm:col-span-2">
          <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
            title
          </span>
          <input
            type="text"
            required
            maxLength={200}
            disabled={busy || !event}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-2.5 outline-none focus:border-primary transition-colors"
          />
        </label>
        <label className="block">
          <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
            starts
          </span>
          <input
            type="datetime-local"
            required
            disabled={busy || !event}
            value={start}
            onChange={(e) => setStart(e.target.value)}
            className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-2.5 outline-none focus:border-primary transition-colors"
          />
        </label>
        <label className="block">
          <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
            ends
          </span>
          <input
            type="datetime-local"
            required
            disabled={busy || !event}
            value={end}
            onChange={(e) => setEnd(e.target.value)}
            className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-2.5 outline-none focus:border-primary transition-colors"
          />
        </label>
        <div className="sm:col-span-2 flex items-center gap-3">
          <button type="submit" className="btn" disabled={busy || !event || !title.trim()}>
            {busy ? 'inscribing…' : '◆ save event identity'}
          </button>
          {note && <span className="font-mono text-[0.78rem] text-warm">▸ {note}</span>}
        </div>
      </form>
    </article>
  );
}

function Stat({
  label,
  value,
  tone = 'normal',
}: {
  label: string;
  value: string;
  tone?: 'primary' | 'accent' | 'warm' | 'muted' | 'normal';
}) {
  const tones: Record<string, string> = {
    primary: 'text-primary',
    accent: 'text-accent',
    warm: 'text-warm',
    muted: 'text-fg-muted',
    normal: 'text-fg',
  };
  return (
    <div className="border border-rule px-3 py-2.5">
      <p className="font-mono text-[0.62rem] uppercase tracking-widest text-fg-dim mb-1">
        {label}
      </p>
      <p className={`font-display italic text-2xl leading-none ${tones[tone]}`}>
        {value}
      </p>
    </div>
  );
}

function ActionCard({
  title,
  count,
  blurb,
  href,
  tone = 'normal',
  glyph,
}: {
  title: string;
  count: number;
  blurb: string;
  href: string;
  tone?: 'primary' | 'accent' | 'warm' | 'muted' | 'normal';
  glyph: string;
}) {
  const accentMap: Record<string, string> = {
    primary: 'text-primary',
    accent: 'text-accent animate-pulse-glow',
    warm: 'text-warm',
    muted: 'text-fg-dim',
    normal: 'text-fg-muted',
  };
  return (
    <li>
      <Link
        href={href}
        className="ascii-frame block p-4 no-underline group hover:border-primary transition-colors"
      >
        <header className="flex items-baseline justify-between gap-3 mb-1.5">
          <span className={`text-xl ${accentMap[tone]}`} aria-hidden>
            {glyph}
          </span>
          <span className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim tabular-nums">
            {count}
          </span>
        </header>
        <p className="font-display italic text-lg text-fg group-hover:text-primary transition-colors">
          {title}
        </p>
        <p className="text-fg-muted text-[0.78rem] leading-snug mt-1">{blurb}</p>
      </Link>
    </li>
  );
}
