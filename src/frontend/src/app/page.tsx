'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { AsciiDivider } from '../components/ascii-divider';
import { StatusBadge } from '../components/status-badge';
import { LiveCountdown } from '../components/live-countdown';
import { WinnerShowcase, type Winner } from '../components/winner-showcase';
import { DitheredImage } from '../components/dithered-image';
import {
  api,
  STATIC_DEMO,
  type AnnouncementDTO,
  type LeaderboardDTO,
  type ParticipantDTO,
  type PhaseDTO,
  type ProjectDTO,
  type TrackDTO,
} from '../lib/api';
import { STATES, type ImageVariant, type ParticipantMock, type PhaseMock, type StageData, type TrackMock } from '../lib/mocks';
import { useEvent } from '../lib/use-stage';
import { usePreset } from '../lib/use-preset';
import { deadlineFor, displayInstant } from '../lib/time';

const TITLE_ACCENT_CLASS: Record<StageData['hero']['titleAccent'], string> = {
  primary: 'text-primary',
  warm: 'text-warm',
  accent: 'text-accent',
  muted: 'text-fg-muted',
};

const COUNTDOWN_TONE: Record<StageData['hero']['titleAccent'], 'primary' | 'warm' | 'accent' | 'muted'> = {
  primary: 'primary',
  warm: 'warm',
  accent: 'accent',
  muted: 'muted',
};

/**
 * Per-stage specimen — the dithered hero image grows with the ritual.
 *  seed (a botanical motif)        →  variant
 *  DRAFT     'specimen·seed'       →  lattice (latent grid)
 *  OPEN      'specimen·sprout'     →  sprout (active growth)
 *  FROZEN    'specimen·bloom'      →  bloom (peak)
 *  FINAL     'specimen·fruit'      →  nucleus (the named)
 *  ARCHIVED  'specimen·dried'      →  lattice (pressed)
 */
const SPECIMEN_BY_STATE: Record<
  StageData['state'],
  { seed: string; variant: ImageVariant }
> = {
  DRAFT: { seed: 'specimen·seed', variant: 'lattice' },
  OPEN: { seed: 'specimen·sprout', variant: 'sprout' },
  FROZEN: { seed: 'specimen·bloom', variant: 'bloom' },
  FINAL: { seed: 'specimen·fruit', variant: 'nucleus' },
  ARCHIVED: { seed: 'specimen·dried', variant: 'lattice' },
};

interface ProposalItem {
  key: string;
  idLabel: string;
  href: string;
  title: string;
  blurb: string;
  proposer: string;
  track: string;
  rank?: number;
  score?: number;
}

interface LiveView {
  proposals: ProposalItem[];
  projectTotal: number;
  participants: ParticipantMock[];
  participantCount: number;
  waitlistCount: number;
  tracks: TrackMock[];
  phases: PhaseMock[];
  winners: Winner[];
}

const TRACK_GLYPHS = ['◆', '◇', '▰', '✦', '▢'];
const PHASE_GLYPHS = ['◇', '◆', '▢'];

function fmtDay(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

function buildLiveView(
  projects: ProjectDTO[],
  parts: ParticipantDTO[],
  tracksDto: TrackDTO[],
  phasesDto: PhaseDTO[],
  board: LeaderboardDTO | null,
): LiveView {
  const trackName = (id: string | null) =>
    tracksDto.find((t) => t.id === id)?.name ?? '—';
  const proposerName = (id: string) =>
    parts.find((pa) => pa.id === id)?.display_name ?? '?';

  const byNewest = [...projects].sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
  const proposals: ProposalItem[] = byNewest.slice(0, 5).map((p) => ({
    key: p.id,
    idLabel: `#${p.id.slice(0, 6)}`,
    href: `/project/?id=${p.id}`,
    title: p.title,
    blurb: (p.description ?? '').split('\n')[0].slice(0, 140),
    proposer: proposerName(p.proposed_by_participant_id),
    track: trackName(p.track_id),
  }));

  const active = parts.filter((pa) => !pa.is_waiting);
  const waiting = parts.length - active.length;
  const participants: ParticipantMock[] = active.slice(0, 6).map((pa) => ({
    handle: pa.display_name,
    kind: (pa.type === 'team' ? 'team' : pa.type === 'agent' ? 'agent' : 'human') as
      | 'human'
      | 'agent'
      | 'team',
    meta: pa.affiliation ?? pa.type,
    waitlist: Boolean(pa.is_waiting),
  }));

  const tracks: TrackMock[] = tracksDto.map((t, i) => ({
    name: t.name,
    glyph: TRACK_GLYPHS[i % TRACK_GLYPHS.length],
    count: projects.filter((p) => p.track_id === t.id).length,
    blurb: t.description ?? '',
  }));

  const now = Date.now();
  const phases: PhaseMock[] = phasesDto.map((ph, i) => {
    const start = ph.starts_at ? new Date(ph.starts_at).getTime() : null;
    const end = ph.ends_at ? new Date(ph.ends_at).getTime() : null;
    const status: PhaseMock['status'] =
      end !== null && now >= end
        ? 'completed'
        : start !== null && now >= start
          ? 'active'
          : 'upcoming';
    return {
      name: ph.name,
      glyph: PHASE_GLYPHS[i % PHASE_GLYPHS.length],
      range:
        ph.starts_at && ph.ends_at
          ? `${fmtDay(ph.starts_at)} – ${fmtDay(ph.ends_at)}`
          : 'unscheduled',
      epigraph: ph.description ?? '',
      status,
    };
  });

  const winners: Winner[] = (board?.entries ?? []).slice(0, 3).map((row) => {
    const project = row.project;
    const detail = project && projects.find((p) => p.id === project.id);
    return {
      id: row.participant.id,
      href: project ? `/project/?id=${project.id}` : undefined,
      title: project?.title ?? row.participant.display_name,
      track: trackName(project?.track_id ?? null),
      blurb: (detail?.description ?? '').split('\n')[0].slice(0, 140),
      proposer: row.participant.display_name,
      rank: row.rank,
      score: row.score,
    };
  });

  return {
    proposals,
    projectTotal: projects.length,
    participants,
    participantCount: active.length,
    waitlistCount: waiting,
    tracks,
    phases,
    winners,
  };
}

export default function HomePage() {
  const preset = usePreset();
  const { event, stage: data, can, refresh } = useEvent();
  const [announcements, setAnnouncements] = useState<AnnouncementDTO[]>([]);
  const [liveView, setLiveView] = useState<LiveView | null>(null);
  const { state, hero } = data;
  const published = state === 'FINAL' || state === 'ARCHIVED';

  useEffect(() => {
    if (STATIC_DEMO) return;
    void api.announcements().then(setAnnouncements);
  }, []);

  useEffect(() => {
    if (!event?.id) {
      setLiveView(null);
      return;
    }
    let disposed = false;
    void Promise.all([
      api.projects(), api.participants(), api.tracks(), api.phases(),
      published ? api.leaderboard(undefined, 3) : null,
    ]).then(([projects, parts, tracks, phases, board]) => {
      const finalBoard = board && (!board.event_id || board.event_id === event.id) &&
        ['FINAL', 'ARCHIVED'].includes(board.event_state) ? board : null;
      if (!disposed) setLiveView(buildLiveView(projects, parts, tracks, phases, finalBoard));
    }).catch(() => {
      if (!disposed) setLiveView(null);
    });
    return () => { disposed = true; };
  }, [event, published]);

  if (!STATIC_DEMO && !event) {
    return (
      <section className="mx-auto w-full max-w-6xl px-6 py-24">
        <h1 className="font-display italic text-4xl mb-4">HackRitual</h1>
        {event === undefined ? <p>Reading the event…</p> : (
          <p role="alert">The event could not be loaded. <button className="btn" onClick={refresh}>Retry</button></p>
        )}
      </section>
    );
  }

  const phases = STATIC_DEMO ? data.phases : liveView?.phases ?? [];
  const participants = STATIC_DEMO ? data.participants : liveView?.participants ?? [];
  const tracks = STATIC_DEMO ? data.tracks : liveView?.tracks ?? [];
  const winners = STATIC_DEMO ? data.winners : published ? liveView?.winners : [];
  const proposalItems: ProposalItem[] = !STATIC_DEMO
    ? liveView?.proposals ?? []
    : data.proposals.map((p) => ({
        key: String(p.id),
        idLabel: String(p.id).padStart(3, '0'),
        href: `/projects/${p.id}/`,
        title: p.title,
        blurb: p.blurb,
        proposer: p.proposer,
        track: p.track,
        rank: p.rank,
        score: p.score,
      }));
  const participantCount = STATIC_DEMO ? data.participantCount : liveView?.participantCount ?? 0;
  const waitlistCount = STATIC_DEMO ? data.waitlistCount : liveView?.waitlistCount ?? 0;
  const whenLine = event ? `${displayInstant(event.start)} – ${displayInstant(event.end)}` : 'May 14 – May 16, 2026';
  const seeAll = STATIC_DEMO
    ? data.proposalsSeeAll
    : { label: `see all ${liveView?.projectTotal ?? 0} →`, href: '/projects/' };
  const cutoff = event && deadlineFor(event, 'submit');
  const deadline = state === 'DRAFT' ? event?.start : can('submit') ? cutoff ?? event?.end : undefined;
  const primary = !STATIC_DEMO && state === 'DRAFT' && !can('register')
    ? { href: '/signin/', label: 'sign in' }
    : !STATIC_DEMO && published
      ? { href: '/leaderboard/', label: 'read the verdict' }
      : hero.primaryCta;
  const secondary = hero.secondaryCta.href === '/pages/rites/'
    ? { href: STATIC_DEMO ? '/pages/?slug=rites' : '/pages/', label: 'read the event pages' }
    : !STATIC_DEMO && state === 'ARCHIVED'
      ? { href: '/submissions/', label: 'see all submissions' }
      : hero.secondaryCta;

  const heroAccent = TITLE_ACCENT_CLASS[hero.titleAccent];

  return (
    <div>
      {/* ━━━━━━━━━━━━━━━━━━━━━━ HERO ━━━━━━━━━━━━━━━━━━━━━━ */}
      <section className="relative overflow-hidden border-b border-rule">
        <div aria-hidden className="absolute inset-0 grid-bg opacity-50" />

        {/* corner botanical, swapped per stage */}
        <pre
          aria-hidden
          className="hidden md:block absolute left-3 bottom-4 text-fg-dim text-[10px] leading-[1.05] select-none pointer-events-none whitespace-pre opacity-70"
        >
          {data.botanical}
        </pre>

        {/* faint stage label, behind the title */}
        <span
          aria-hidden
          className={`absolute right-6 top-12 font-mono text-[clamp(4rem,12vw,12rem)] leading-none ${heroAccent} opacity-[0.04] pointer-events-none select-none uppercase tracking-tighter`}
        >
          {state}
        </span>

        <div className="relative mx-auto w-full max-w-6xl px-6 py-24 lg:py-32 grid gap-10 lg:grid-cols-[1.6fr_1fr] items-center">
        <div>
          <p className="prompt font-mono text-[0.8rem] text-fg-muted tracking-wider mb-6">
            {hero.eyebrowCall}
            <span className="animate-cursor-blink text-primary">▍</span>
          </p>

          <h1 className="font-display italic text-fg leading-[0.95] mb-8 max-w-4xl">
            <span className="block text-[clamp(2.2rem,6.5vw,5.2rem)] text-fg-muted">
              {hero.titleTop}
            </span>
            <span
              className={`block text-[clamp(2.8rem,8.5vw,6.6rem)] ${heroAccent} ${
                hero.flicker ? 'animate-flicker' : ''
              }`}
            >
              {hero.titleBottom}
            </span>
          </h1>

          {preset?.welcome && (
            <p className="ritual mb-6 max-w-xl break-words text-lg leading-relaxed">{preset.welcome}</p>
          )}
          <div className="space-y-3 font-mono text-[0.85rem] text-fg-muted mb-10">
            <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="text-fg-dim">when</span>
              <span className="text-fg">{whenLine}</span>
              <span className="text-fg-dim">/</span>
              <span className="text-fg-dim">where</span>
              <span className="text-fg break-words">{preset?.location ?? 'a single container, anywhere'}</span>
            </p>
            <StatusBadge state={state} />
            {deadline && (
              <LiveCountdown
                label={state === 'DRAFT' ? 'scheduled start in' : cutoff ? 'hand-ins close in' : 'scheduled end in'}
                deadline={deadline}
                tone={COUNTDOWN_TONE[hero.titleAccent]}
              />
            )}
          </div>

          <div className="flex flex-wrap items-center gap-4">
            <Link href={primary.href} className="btn">
              <span aria-hidden>▸</span>
              {primary.label}
            </Link>
            <a href={secondary.href} className="btn btn-ghost">
              {secondary.label}
            </a>
          </div>

          <p className="ritual mt-16 max-w-xl text-fg-muted text-[1.05rem] leading-relaxed">
            {STATIC_DEMO ? hero.epigraph : {
              DRAFT: can('register') ? 'The circle is being drawn. Petitions are open.' : 'Registration is closed. Existing keys still work.',
              OPEN: can('submit') ? 'Save a draft, attach your evidence and seal the version you want judged.' : 'Submissions are closed.',
              FROZEN: 'The forge has cooled. The judges are weighing the final versions.',
              FINAL: 'The verdict is inscribed. The standings are final.',
              ARCHIVED: 'The ritual is complete. The record is sealed.',
            }[state]}
          </p>
        </div>

        {/* the specimen — dithered, stage-aware */}
        <aside className="hidden lg:block relative">
          <div className="ascii-frame overflow-hidden">
            <DitheredImage
              seed={SPECIMEN_BY_STATE[state].seed}
              variant={SPECIMEN_BY_STATE[state].variant}
              alt={`${state} specimen`}
              className="aspect-square w-full"
              caption={`specimen · ${state.toLowerCase()}`}
            />
          </div>
          <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mt-3 text-center">
            ◇ &nbsp; the ritual&apos;s specimen at this stage &nbsp; ◇
          </p>
        </aside>
        </div>
      </section>

      {/* ━━━━━━━━━━━━━━━━━━━ DISPATCHES ━━━━━━━━━━━━━━━━━ */}
      {announcements.length > 0 && (
        <section className="border-b border-rule bg-bg-elev/40">
          <div className="mx-auto w-full max-w-6xl px-6 py-10">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-5">
              ▸ dispatches from the keeper
            </p>
            <ul
              className={`grid gap-4 ${
                announcements.length >= 3
                  ? 'md:grid-cols-3'
                  : announcements.length === 2
                    ? 'md:grid-cols-2'
                    : ''
              }`}
            >
              {announcements.slice(0, 3).map((a) => (
                <li key={a.id} className="ascii-frame p-5">
                  <p className="font-mono text-[0.68rem] uppercase tracking-widest text-fg-dim mb-2">
                    {new Date(a.created_at).toLocaleDateString(undefined, {
                      month: 'short',
                      day: 'numeric',
                    })}
                  </p>
                  <h2 className="font-display italic text-xl text-fg mb-2">{a.title}</h2>
                  <p className="text-fg-muted text-[0.9rem] leading-relaxed whitespace-pre-line">
                    {a.body}
                  </p>
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}

      {/* ━━━━━━━━━━━━━━━━━━━━━━ STATE STRIP ━━━━━━━━━━━━━━━━ */}
      <section className="border-b border-rule">
        <div className="mx-auto w-full max-w-6xl px-6 py-7 flex flex-wrap items-center gap-x-6 gap-y-3">
          <span className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim">
            the five states
          </span>
          <ol className="flex flex-wrap items-center gap-x-3 gap-y-2 font-mono text-[0.78rem] uppercase tracking-wider">
            {STATES.map((s, i) => {
              const isCurrent = s === state;
              const isPast = STATES.indexOf(s) < STATES.indexOf(state);
              return (
                <li key={s} className="inline-flex items-center gap-3">
                  <span
                    className={
                      isCurrent
                        ? 'text-primary'
                        : isPast
                          ? 'text-fg-muted line-through decoration-rule decoration-[0.5px]'
                          : 'text-fg-dim'
                    }
                  >
                    {isCurrent && <span aria-hidden className="mr-1">▸</span>}
                    {s.toLowerCase()}
                  </span>
                  {i < STATES.length - 1 && (
                    <span className="text-fg-dim" aria-hidden>─</span>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      </section>

      {/* ━━━━━━━━━━━━━━━━━━━━━━ WINNERS (FINAL & ARCHIVED) ━━━━ */}
      {winners && winners.length > 0 && <WinnerShowcase winners={winners} />}

      {/* ━━━━━━━━━━━━━━━━━━━━━━ PHASES ━━━━━━━━━━━━━━━━━━━━━ */}
      <section className="mx-auto w-full max-w-6xl px-6 py-16">
        <AsciiDivider label="the phases within" />

        <div className="grid gap-5 md:grid-cols-3">
          {phases.map((p) => {
            const live = p.status === 'active';
            const done = p.status === 'completed';
            return (
              <article
                key={p.name}
                className={`ascii-frame p-6 transition-colors ${
                  live ? 'border-primary' : ''
                }`}
              >
                <header className="flex items-center justify-between mb-4">
                  <span
                    className={`font-mono uppercase tracking-widest text-[0.7rem] ${
                      live ? 'text-primary' : done ? 'text-fg-muted' : 'text-fg-dim'
                    }`}
                  >
                    {live ? '▸ live' : p.status}
                  </span>
                  <span
                    className={`text-2xl ${
                      live ? 'text-primary animate-pulse-glow' : done ? 'text-fg-muted' : 'text-fg-dim'
                    }`}
                    aria-hidden
                  >
                    {p.glyph}
                  </span>
                </header>
                <h3
                  className={`font-display italic text-2xl mb-1.5 ${
                    done ? 'text-fg-muted' : 'text-fg'
                  }`}
                >
                  {p.name}
                </h3>
                <p className="font-mono text-[0.75rem] text-fg-muted mb-3 tabular-nums">
                  {p.range}
                </p>
                <p className="ritual text-fg-muted text-[0.98rem]">{p.epigraph}</p>
              </article>
            );
          })}
        </div>
      </section>

      {/* ━━━━━━━━━━━━━━━━━━━━━━ FORGE STATUS ━━━━━━━━━━━━━━ */}
      <section className="mx-auto w-full max-w-6xl px-6 pb-16">
        <AsciiDivider label="from the forge" glyph="▰" />

        <div className="grid gap-8 lg:grid-cols-2">
          {/* proposals */}
          <div>
            <div className="mb-4 flex items-baseline justify-between gap-4">
              <h2 className="font-display italic text-2xl text-fg">
                {STATIC_DEMO ? data.proposalsHeading : 'latest proposals'}
              </h2>
              <Link
                href={seeAll.href}
                className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-muted hover:text-primary"
              >
                {seeAll.label}
              </Link>
            </div>
            {proposalItems.length === 0 ? (
              <p className="ritual text-fg-muted text-[1rem] leading-relaxed">
                Nothing has been forged yet. The seeds wait for the appointed hour.
              </p>
            ) : (
              <ol className="font-mono text-[0.85rem]">
                {proposalItems.map((p) => (
                  <li
                    key={p.key}
                    className="grid grid-cols-[auto_1fr_auto] items-baseline gap-x-4 py-4 border-t border-rule first:border-t-0 group"
                  >
                    <span className="text-fg-dim tabular-nums">
                      {p.rank ? (
                        <span className="text-accent">#{p.rank}</span>
                      ) : (
                        p.idLabel
                      )}
                    </span>
                    <div>
                      <Link
                        href={p.href}
                        className="text-fg group-hover:text-primary transition-colors"
                      >
                        {p.title}
                      </Link>
                      <p className="text-fg-muted text-[0.78rem] mt-1 leading-snug">
                        {p.blurb}
                      </p>
                      <p className="text-fg-dim text-[0.72rem] mt-1 uppercase tracking-wider">
                        by {p.proposer}
                        {p.score && (
                          <span className="text-accent tabular-nums">
                            {' · '}
                            {p.score.toFixed(1)}
                          </span>
                        )}
                      </p>
                    </div>
                    <span className="font-mono text-[0.7rem] uppercase tracking-widest text-warm">
                      [{p.track}]
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </div>

          {/* participants */}
          <div>
            <div className="mb-4 flex items-baseline justify-between gap-4">
              <h2 className="font-display italic text-2xl text-fg">
                {STATIC_DEMO ? data.participantsHeading : 'the gathered'}
              </h2>
              <Link
                href="/participants/"
                className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-muted hover:text-primary"
              >
                see all {participantCount} →
              </Link>
            </div>
            {participants.length === 0 ? (
              <p className="ritual text-fg-muted text-[1rem]">
                The circle stands empty. It will not be so for long.
              </p>
            ) : (
              <ul className="font-mono text-[0.85rem]">
                {participants.map((p) => (
                  <li
                    key={p.handle}
                    className="grid grid-cols-[1fr_auto_auto] items-baseline gap-x-4 py-3 border-t border-rule first:border-t-0"
                  >
                    <span className="text-fg">{p.handle}</span>
                    <span className="text-fg-dim text-[0.72rem] uppercase tracking-wider">
                      {p.meta}
                    </span>
                    <span
                      className={`text-[0.7rem] uppercase tracking-widest font-mono ${
                        p.kind === 'human'
                          ? 'text-fg-muted'
                          : p.kind === 'agent'
                            ? 'text-accent'
                            : 'text-primary'
                      }`}
                    >
                      [{p.kind}]
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {waitlistCount > 0 && (
              <p className="mt-4 font-mono text-[0.72rem] text-fg-dim uppercase tracking-widest">
                waitlist <span className="text-warm">{waitlistCount} pending</span>
              </p>
            )}
          </div>
        </div>
      </section>

      {/* ━━━━━━━━━━━━━━━━━━━━━━ TRACKS ━━━━━━━━━━━━━━━━━━━━━ */}
      <section className="mx-auto w-full max-w-6xl px-6 pb-20">
        <AsciiDivider label="the tracks" />

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {tracks.map((t) => (
            <Link
              key={t.name}
              href={`/tracks/${t.name}/`}
              className="ascii-frame p-5 group no-underline transition-colors hover:border-primary"
            >
              <div className="flex items-center justify-between mb-2">
                <span
                  aria-hidden
                  className="text-primary text-2xl group-hover:animate-pulse-glow"
                >
                  {t.glyph}
                </span>
                <span className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim">
                  {t.count} {t.count === 1 ? 'proposal' : 'proposals'}
                </span>
              </div>
              <h3 className="font-mono text-[0.95rem] text-fg group-hover:text-primary transition-colors">
                {t.name}
              </h3>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}
