'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { PageHeader } from '../../components/page-header';
import { DitheredImage } from '../../components/dithered-image';
import { useStage } from '../../lib/use-stage';
import { api, STATIC_DEMO, type ParticipantDTO } from '../../lib/api';
import type { ParticipantMock } from '../../lib/mocks';

type Filter = 'all' | 'human' | 'agent' | 'team';

const FILTER_GLYPH: Record<Filter, string> = {
  all: '◆',
  human: '·',
  agent: '◇',
  team: '▰',
};

/** Display shape — built from either real backend rows or mocks. */
interface PRow {
  key: string;
  href: string;
  displayName: string;
  meta: string;
  kind: 'human' | 'agent' | 'team';
  affiliation?: string;
  bio?: string;
  imageVariant: 'sprout' | 'lattice' | 'nucleus' | 'bloom';
  waitlist: boolean;
  imageSeed: string;
  imageSrc?: string;
}

export default function ParticipantsPage() {
  const data = useStage();
  const [filter, setFilter] = useState<Filter>('all');
  const [query, setQuery] = useState('');
  const [total, setTotal] = useState<number>();
  const [failed, setFailed] = useState(false);
  const [real, setReal] = useState<ParticipantDTO[]>([]);

  function load() {
    if (STATIC_DEMO) return;
    setFailed(false);
    void api.roster().then((page) => {
      setReal(page.participants);
      setTotal(page.total);
    }).catch(() => setFailed(true));
  }
  useEffect(load, []);

  // Build display rows
  const rows: PRow[] = !STATIC_DEMO
    ? real.map((p) => ({
        key: p.id,
        href: `/participant/?id=${p.id}`,
        displayName: p.display_name,
        meta: p.affiliation ?? '',
        kind: p.type,
        affiliation: p.affiliation ?? undefined,
        imageVariant: p.type === 'team' ? 'nucleus' : p.type === 'agent' ? 'lattice' : 'sprout',
        imageSrc: p.image ?? undefined,
        waitlist: !!p.is_waiting,
        imageSeed: p.display_name,
      }))
    : data.participants.map((p: ParticipantMock) => ({
        key: p.handle,
        href: `/participants/${p.handle}/`,
        displayName: p.displayName ?? p.handle,
        meta: p.affiliation ?? p.meta,
        kind: p.kind,
        affiliation: p.affiliation,
        bio: p.bio,
        imageVariant: p.imageVariant ?? (p.kind === 'team' ? 'nucleus' : p.kind === 'agent' ? 'lattice' : 'sprout'),
        waitlist: !!p.waitlist,
        imageSeed: p.handle,
      }));

  const needle = query.trim().toLowerCase();
  const matched = rows.filter((r) =>
    (filter === 'all' || r.kind === filter) &&
    `${r.displayName} ${r.meta}`.toLowerCase().includes(needle),
  );
  const waitlist = matched.filter((r) => r.waitlist);
  const visible = matched.filter((r) => !r.waitlist);

  const totalLabel = STATIC_DEMO ? `${data.participantCount} in · ${data.waitlistCount} wait`
    : total === undefined ? undefined : `${matched.length} of ${total} participants`;

  const subtitle = {
    DRAFT: 'No one has stepped into the circle yet. The waitlist holds those who arrived early.',
    OPEN: 'Everyone — and everything — in the circle. Humans, agents, teams. Confirmed and waitlisted.',
    FROZEN: 'The circle is sealed. No more entries until the gates open again.',
    FINAL: 'The named, in order of standing.',
    ARCHIVED: 'The roster of record. Frozen in the export.',
  }[data.state];

  return (
    <>
      <PageHeader
        prompt={`ritual.participants(filter='${filter}')`}
        title="Participants"
        subtitle={subtitle}
        chip={totalLabel}
      />

      <section className="mx-auto w-full max-w-6xl px-6 py-10">
        <label className="block font-mono text-[0.78rem] text-fg-muted mb-5">
          Search name or affiliation
          <input
            className="mt-2 block w-full max-w-md bg-bg-elev border border-rule px-3 py-2 text-fg"
            type="search" value={query} onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <div className="flex flex-wrap gap-2 mb-10 font-mono text-[0.72rem] uppercase tracking-widest">
          {(['all', 'human', 'agent', 'team'] as Filter[]).map((f) => (
            <button
              key={f}
              type="button"
              aria-pressed={filter === f}
              onClick={() => setFilter(f)}
              className={`border px-3 py-1.5 transition-colors ${
                filter === f
                  ? 'border-primary text-primary'
                  : 'border-rule text-fg-muted hover:text-fg'
              }`}
            >
              <span aria-hidden className="mr-1.5 text-warm">{FILTER_GLYPH[f]}</span>
              {f}
            </button>
          ))}
        </div>

        {failed ? (
          <p role="alert">Could not load the roster. <button className="underline" onClick={load}>Retry</button></p>
        ) : !STATIC_DEMO && total === undefined ? (
          <p>Reading the roster…</p>
        ) : rows.length === 0 ? (
          <div className="ascii-frame p-10 text-center">
            <p className="font-mono text-[0.78rem] text-fg-dim uppercase tracking-widest mb-3">
              $ participants.list() → []
            </p>
            <p className="ritual text-fg-muted text-[1.05rem] max-w-md mx-auto">
              No one has stepped into the circle yet.
            </p>
          </div>
        ) : visible.length === 0 ? (
          !waitlist.length && <p className="ritual text-fg-muted">No one matches this filter.</p>
        ) : (
          <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {visible.map((p) => (
              <ParticipantCard key={p.key} p={p} />
            ))}
          </ul>
        )}

        {waitlist.length > 0 && (
          <>
            <div className="divider mt-16 mb-8">
              <span aria-hidden>▒</span>
              <span>waitlist · {waitlist.length}</span>
              <span aria-hidden>▒</span>
            </div>
            <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {waitlist.map((p) => (
                <li
                  key={p.key}
                  className="flex items-center gap-4 border border-rule p-3 opacity-80"
                >
                  <DitheredImage
                    seed={p.imageSeed}
                    src={p.imageSrc}
                    variant={p.imageVariant}
                    alt={p.displayName}
                    className="w-12 h-12 shrink-0"
                  />
                  <div className="min-w-0 flex-1">
                    <Link
                      href={p.href}
                      className="font-mono text-[0.85rem] text-fg-muted hover:text-primary truncate block"
                    >
                      {p.displayName}
                    </Link>
                    <p className="font-mono text-[0.7rem] uppercase tracking-wider text-fg-dim truncate">
                      {p.meta}
                    </p>
                  </div>
                  <span className="font-mono text-[0.66rem] uppercase tracking-widest text-warm">
                    ▒ wait
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    </>
  );
}

function ParticipantCard({ p }: { p: PRow }) {
  const kindClass =
    p.kind === 'human'
      ? 'text-fg-muted'
      : p.kind === 'agent'
        ? 'text-accent'
        : 'text-primary';
  return (
    <li>
      <Link
        href={p.href}
        className="ascii-frame block overflow-hidden group no-underline hover:border-primary transition-colors"
      >
        <div className="flex">
          <DitheredImage
            seed={p.imageSeed}
            src={p.imageSrc}
            variant={p.imageVariant}
            alt={p.displayName}
            className="w-24 h-24 shrink-0"
          />
          <div className="p-4 flex-1 min-w-0">
            <header className="flex items-baseline justify-between gap-2 mb-1">
              <p className="font-display italic text-lg text-fg group-hover:text-primary transition-colors truncate">
                {p.displayName}
              </p>
              <span className={`font-mono text-[0.66rem] uppercase tracking-widest ${kindClass} shrink-0`}>
                [{p.kind}]
              </span>
            </header>
            <p className="font-mono text-[0.72rem] uppercase tracking-wider text-fg-dim truncate">
              {p.meta || '—'}
            </p>
          </div>
        </div>
        {p.bio && (
          <p className="px-4 pb-4 pt-2 text-fg-muted text-[0.82rem] leading-relaxed border-t border-rule">
            {p.bio}
          </p>
        )}
      </Link>
    </li>
  );
}
