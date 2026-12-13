'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { PageHeader } from '../../components/page-header';
import { DitheredImage } from '../../components/dithered-image';
import { useEvent } from '../../lib/use-stage';
import { ActionNotice, FormError, formError } from '../../components/event-form';
import {
  api,
  backendPresent,
  type ProjectDTO,
  type TeamDTO,
  type TrackDTO,
} from '../../lib/api';

interface TeamRow {
  key: string;
  href: string;
  name: string;
  blurb: string;
  members: { handle: string; kind: 'human' | 'agent'; role: 'captain' | 'member' }[];
  project?: string;
  trackHint?: string;
  imageSeed: string;
  imageSrc?: string;
  imageVariant: 'nucleus' | 'sprout' | 'lattice' | 'bloom';
}

export default function TeamsPage() {
  const { stage: data, can, refresh } = useEvent();
  const [live, setLive] = useState<boolean | null>(null);
  const [real, setReal] = useState<TeamDTO[]>([]);
  const [projects, setProjects] = useState<ProjectDTO[]>([]);
  const [tracks, setTracks] = useState<TrackDTO[]>([]);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [joined, setJoined] = useState<TeamDTO>();

  async function join(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !can('teams') || !code.trim()) return;
    setBusy(true);
    setError(undefined);
    try {
      const team = await api.joinTeam(code.trim());
      if (!team?.id || !team.display_name) throw new Error('Missing team receipt');
      setJoined(team);
      setCode('');
      setReal(await api.teams());
    } catch (err) {
      setError(formError(err));
      void refresh();
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void backendPresent().then(async (ok) => {
      if (ok) {
        const [teams, projectList, trackList] = await Promise.all([
          api.teams(),
          api.projects(),
          api.tracks(),
        ]);
        setReal(teams);
        setProjects(projectList);
        setTracks(trackList);
      }
      setLive(ok);
    });
  }, []);

  // live !== false → API data (even when empty); mocks only when backend absent
  const useLive = live !== false;

  const rows: TeamRow[] = useLive
    ? real.map((t) => {
        const project = projects.find(
          (p) => p.proposed_by_participant_id === t.id,
        );
        const track = project
          ? tracks.find((tr) => tr.id === project.track_id)?.name
          : undefined;
        return {
          key: t.id,
          href: `/team/?id=${t.id}`,
          name: t.display_name,
          blurb: t.affiliation ?? 'a team in the circle',
          members: t.members.map((m) => ({
            handle: m.display_name,
            kind: m.kind === 'agent' ? ('agent' as const) : ('human' as const),
            role: (m.role_in_team === 'captain' ? 'captain' : 'member') as
              | 'captain'
              | 'member',
          })),
          project: project?.title,
          trackHint: track,
          imageSeed: t.display_name,
          imageSrc: t.image ?? undefined,
          imageVariant: 'nucleus' as const,
        };
      })
    : data.teams.map((t) => ({
        key: t.handle,
        href: `/teams/${t.handle}/`,
        name: t.name,
        blurb: t.blurb,
        members: t.members,
        project: t.project,
        trackHint: t.trackHint,
        imageSeed: t.handle,
        imageVariant: t.imageVariant ?? 'nucleus',
      }));

  const subtitle = {
    DRAFT: 'Form a team or use the invite code from your captain.',
    OPEN: 'The teams currently at work. A team is any participant of type "team" — humans, agents, or a mix.',
    FROZEN: 'Teams in their final form. Membership is frozen alongside the submissions.',
    FINAL: 'Teams whose work has been judged. The named are named.',
    ARCHIVED: 'The teams of record. Membership preserved in the export.',
  }[data.state];

  return (
    <>
      <PageHeader
        prompt="ritual.teams()"
        title="Teams"
        subtitle={subtitle}
        chip={live === true ? `${rows.length} live` : `${rows.length} formed`}
      />

      <section className="mx-auto w-full max-w-6xl px-6 py-12">
        <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
          {joined ? (
            <p role="status">
              Joined <Link className="text-primary underline" href={`/team/?id=${joined.id}`}>{joined.display_name}</Link>.
              {' '}Choose this team when proposing or saving a draft.
            </p>
          ) : (
            <form onSubmit={join} className="space-y-3">
              <ActionNotice action="teams" />
              <div className="flex flex-wrap items-end gap-3">
                <label className="block font-mono text-[0.72rem] text-fg-dim uppercase tracking-widest">
                  invite code
                  <input
                    type="text" required autoComplete="off" autoCapitalize="none" spellCheck={false}
                    value={code} onChange={(e) => setCode(e.target.value)} readOnly={busy || !can('teams')}
                    className="mt-2 block w-full bg-bg-elev border border-rule text-fg text-[0.9rem] px-3 py-2"
                  />
                </label>
                <button type="submit" className="btn" disabled={busy || !code.trim() || !can('teams')}>
                  {busy ? 'joining…' : 'join team'}
                </button>
              </div>
              <FormError message={error} />
            </form>
          )}
          {can('teams') && (
            <Link href="/teams/new/" className="btn btn-ghost">
              ◆ form a team
            </Link>
          )}
        </div>
        {rows.length === 0 ? (
          <div className="ascii-frame p-10 text-center">
            <p className="font-mono text-[0.78rem] text-fg-dim uppercase tracking-widest mb-3">
              $ teams.list() → []
            </p>
            <p className="ritual text-fg-muted text-[1.05rem] max-w-md mx-auto mb-6">
              No teams yet. When you sign in and propose a project, you can summon one — or join an existing circle.
            </p>
            <Link href="/signin/" className="btn">
              reserve a seat →
            </Link>
          </div>
        ) : (
          <ul className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
            {rows.map((t) => (
              <li key={t.key}>
                <Link
                  href={t.href}
                  className="ascii-frame overflow-hidden group block no-underline hover:border-primary transition-colors"
                >
                  <DitheredImage
                    seed={t.imageSeed}
                    src={t.imageSrc}
                    variant={t.imageVariant}
                    alt={`${t.name} crest`}
                    className="aspect-[3/2] w-full"
                  />
                  <div className="p-5">
                    <header className="flex items-baseline justify-between gap-2 mb-2">
                      <h2 className="font-display italic text-xl text-fg group-hover:text-primary transition-colors">
                        {t.name}
                      </h2>
                      {t.members.length > 0 && (
                        <span className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim">
                          {t.members.length} {t.members.length === 1 ? 'member' : 'members'}
                        </span>
                      )}
                    </header>
                    <p className="text-fg-muted text-[0.85rem] leading-relaxed mb-4">
                      {t.blurb}
                    </p>

                    {t.members.length > 0 && (
                      <ul className="flex flex-wrap gap-1.5 mb-4">
                        {t.members.map((m) => (
                          <li
                            key={m.handle}
                            title={`${m.handle} · ${m.role}`}
                            className="font-mono text-[0.7rem] uppercase tracking-wider border border-rule px-2 py-0.5"
                          >
                            <span
                              className={`mr-1 ${
                                m.kind === 'human' ? 'text-fg-muted' : 'text-accent'
                              }`}
                              aria-hidden
                            >
                              {m.role === 'captain' ? '◆' : m.kind === 'agent' ? '◇' : '·'}
                            </span>
                            <span className="text-fg-muted">{m.handle}</span>
                          </li>
                        ))}
                      </ul>
                    )}

                    {(t.project || t.trackHint) && (
                      <footer className="pt-3 border-t border-rule flex items-baseline justify-between text-[0.72rem] font-mono uppercase tracking-wider">
                        <span className="text-fg-dim">
                          working on{' '}
                          {t.project ? (
                            <span className="text-warm">{t.project}</span>
                          ) : (
                            <span>—</span>
                          )}
                        </span>
                        {t.trackHint && <span className="text-warm">[{t.trackHint}]</span>}
                      </footer>
                    )}
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
