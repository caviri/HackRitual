'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { AwardWinners } from '../../components/award-winners';
import { PageHeader } from '../../components/page-header';
import { ApiError } from '../../lib/api';
import { awardError, awards, type Ballot, type PublicAwards } from '../../lib/awards';
import { useEvent } from '../../lib/use-stage';

function VotingSlip({ ballot, onRecorded }: { ballot: Ballot; onRecorded: (id: string) => void }) {
  const [choice, setChoice] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const recorded = ballot.voted_for;

  async function vote(e: FormEvent) {
    e.preventDefault();
    if (busy || !choice || recorded) return;
    setBusy(true);
    setError('');
    try {
      onRecorded(await awards.vote(ballot.id, choice));
    } catch (failure) {
      // A lost response can follow a committed vote. Check before offering retry.
      const current = await awards.ballots().catch(() => null);
      const saved = current?.find((item) => item.id === ballot.id)?.voted_for;
      if (saved) onRecorded(saved);
      else setError(awardError(failure));
    } finally {
      setBusy(false);
    }
  }

  if (recorded) {
    const selected = ballot.choices.find((item) => item.submission_id === recorded);
    return <p role="status" className="border-l-2 border-accent py-1 pl-4 text-accent">
      {selected ? `Vote recorded for ${selected.title}` : 'Your vote is recorded.'}
    </p>;
  }
  if (!ballot.choices.length) return <p>No eligible work remains after excluding your own projects.</p>;

  return (
    <form onSubmit={vote}>
      <fieldset disabled={busy} className="min-w-0">
        <legend className="mb-3 text-sm text-fg-muted">Choose one final submission</legend>
        {ballot.choices.map((item) => (
          <div key={item.submission_id}
            className={`flex flex-wrap items-center gap-3 border-t border-rule-bright px-3 py-4 focus-within:outline focus-within:outline-accent ${choice === item.submission_id ? 'bg-bg-elev' : ''}`}>
            <label className="flex min-w-0 flex-1 basis-52 cursor-pointer items-center gap-4">
              <input type="radio" name={ballot.id} value={item.submission_id} required
                checked={choice === item.submission_id} className="h-5 w-5 shrink-0 accent-accent"
                onChange={() => { setChoice(item.submission_id); setError(''); }} />
              <span className="min-w-0">
                <span className="block font-display text-2xl leading-tight">{item.title}</span>
                <span className="mt-1 block text-xs text-fg-muted">{item.participant}, version {item.version}</span>
              </span>
            </label>
            <Link href={`/submission/?id=${item.submission_id}`}
              target="_blank" rel="noopener noreferrer" className="text-sm text-accent underline underline-offset-4"
              aria-label={`Review ${item.title} in a new tab`}>
              Review final
            </Link>
          </div>
        ))}
      </fieldset>
      <div className="flex flex-wrap items-center justify-between gap-4 border-t border-dashed border-rule-bright pt-5">
        <p className="text-xs text-fg-muted">Your vote is final once recorded.</p>
        <button type="submit" className="btn disabled:opacity-50" disabled={!choice || busy}>
          {busy ? 'Checking vote…' : 'Cast vote'}
        </button>
      </div>
      {error && <p role="alert" className="mt-4 text-sm text-warm">{error}</p>}
    </form>
  );
}

export default function AwardsPage() {
  const { event } = useEvent();
  const [data, setData] = useState<PublicAwards>();
  const [ballots, setBallots] = useState<Ballot[] | null>([]);
  const [failed, setFailed] = useState(false);
  const revision = useRef(0);

  function record(ballot: Ballot, submissionId: string) {
    // A fresh ballot may belong to a different account on a shared device.
    setBallots((current) => current?.map((item) =>
      item === ballot ? { ...item, voted_for: submissionId } : item,
    ) ?? null);
  }

  const load = useCallback(async () => {
    const request = ++revision.current;
    try {
      const result = await awards.list();
      const slips = result.categories.some((entry) => entry.state === 'open')
        ? await awards.ballots().catch((error) => {
            if (error instanceof ApiError && error.status === 401) return null;
            throw error;
          })
        : [];
      if (request === revision.current) {
        setData(result);
        setBallots(slips);
        setFailed(false);
      }
    } catch {
      if (request === revision.current) setFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
    const resume = () => { if (!document.hidden) void load(); };
    const poll = setInterval(resume, 30_000);
    window.addEventListener('focus', resume);
    return () => {
      ++revision.current;
      clearInterval(poll);
      window.removeEventListener('focus', resume);
    };
  }, [load, event?.state]);

  return (
    <>
      <PageHeader prompt="ritual.awards()" title="Awards and voting" back="/projects/" backLabel="projects"
        subtitle="Jury and audience choices are separate from the automatic leaderboard." />
      <section className="mx-auto w-full max-w-6xl px-6 py-10">
        {failed ? (
          <p role="alert">Unable to check the ballots. <button className="underline" onClick={load}>Retry</button></p>
        ) : !data ? <p>Checking awards…</p> : !data.enabled ? (
          <p>No awards are open for this event.</p>
        ) : (
          <div className="grid items-start gap-10 lg:grid-cols-[minmax(0,1fr)_16rem]">
            <div className="min-w-0 space-y-10">
              {data.categories.map((category) => {
                const ballot = ballots?.find((item) => item.id === category.id);
                return (
                  <article key={category.id} className="space-y-4 [overflow-wrap:anywhere]">
                    <header>
                      <p className="mb-1 text-sm text-primary">
                        {category.electorate === 'jury' ? 'Jury award' : 'Audience award'}
                      </p>
                      <h2 className="font-display text-3xl leading-tight">{category.title}</h2>
                      <p className="mt-2 max-w-prose text-sm text-fg-muted">{category.criteria}</p>
                    </header>
                    {category.state === 'published' ? <AwardWinners winners={category.winners} />
                      : category.state === 'closed' ? <p>Voting closed. Results have not been published.</p>
                      : event?.state !== 'FROZEN' ? <p>Voting is paused.</p>
                      : !ballots ? <Link className="btn" href="/signin/">Sign in to check eligibility</Link>
                      : ballot ? <VotingSlip key={ballot.voted_for} ballot={ballot}
                          onRecorded={(id) => record(ballot, id)} />
                      : <p className="text-sm text-fg-muted">This ballot is unavailable for your account.</p>}
                  </article>
                );
              })}
            </div>
            <aside className="space-y-4 border-t border-rule-bright pt-4 text-sm text-fg-muted">
              <h2 className="font-display text-2xl text-fg">Ballot rules</h2>
              <p>One vote per account in each category. Tied leaders share the award.</p>
              <p>Audience votes are open to confirmed participants. Jury votes require an assignment.</p>
              <p>Your projects and your team’s work are excluded.</p>
              <button className="btn btn-ghost" onClick={load}>Refresh awards</button>
            </aside>
          </div>
        )}
      </section>
    </>
  );
}
