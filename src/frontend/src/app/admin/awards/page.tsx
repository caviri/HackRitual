'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { AwardWinners } from '../../../components/award-winners';
import { PageHeader } from '../../../components/page-header';
import {
  awardError, awards, type AdminCategory, type AwardAction, type AwardDesk, type AwardDraft,
} from '../../../lib/awards';
import { useEvent } from '../../../lib/use-stage';

const blank: AwardDraft = { title: '', criteria: '', electorate: 'audience', judge_ids: [] };
const field = 'mt-2 block w-full border border-rule-bright bg-bg px-3 py-2 text-fg focus:outline-accent';
const states = { draft: 'Private draft', open: 'Voting open', closed: 'Voting closed', published: 'Published' };

export default function AwardDeskPage() {
  const { event } = useEvent();
  const [desk, setDesk] = useState<AwardDesk>();
  const [editing, setEditing] = useState<string>();
  const [draft, setDraft] = useState<AwardDraft>(blank);
  const [search, setSearch] = useState('');
  const [confirm, setConfirm] = useState<string>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const title = useRef<HTMLInputElement>(null);
  const canDraft = !!event && ['DRAFT', 'OPEN', 'FROZEN'].includes(event.state);
  const canOpen = event?.state === 'FROZEN';
  const canClose = canOpen || event?.state === 'FINAL';

  const refresh = useCallback(async () => {
    setPending(true);
    try {
      setDesk(await awards.desk());
      setError('');
      setNotice('');
      setConfirm(undefined);
    } catch {
      setError('The award list could not be loaded. Refresh to try again.');
    } finally {
      setPending(false);
    }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);

  function edit(category?: AdminCategory) {
    setEditing(category?.id);
    setDraft(category ? {
      title: category.title, criteria: category.criteria,
      electorate: category.electorate, judge_ids: category.judge_ids,
    } : blank);
    setSearch('');
    setConfirm(undefined);
    setError('');
    setNotice('');
    if (category) title.current?.focus();
  }

  async function update(request: () => Promise<AdminCategory>) {
    if (pending || !desk) return;
    setError('');
    setNotice('');
    setPending(true);
    try {
      const saved = await request();
      const categories = desk.categories.filter((category) => category.id !== saved.id);
      categories.push(saved);
      categories.sort((a, b) => a.title.localeCompare(b.title));
      setDesk({ ...desk, categories });
      setConfirm(undefined);
      if (saved.state === 'draft') edit();
      setNotice(`${saved.title} — ${states[saved.state]}`);
    } catch (failure) {
      setError(awardError(failure));
    } finally {
      setPending(false);
    }
  }

  function save(e: FormEvent) {
    e.preventDefault();
    void update(() => awards.save(draft, editing));
  }

  function controls(category: AdminCategory) {
    const change = (action: AwardAction) => update(() => awards.change(category.id, action));
    if (category.state === 'published') return null;
    if (category.state === 'draft') return (
      <>
        <button className="btn btn-ghost" onClick={() => edit(category)} disabled={!canDraft}>Edit draft</button>
        {canOpen && <button className="btn" onClick={() => change('open')} disabled={editing === category.id}>
          Open voting
        </button>}
      </>
    );
    if (!canClose) return null;
    const closing = category.state === 'open';
    if (!closing && !category.winners.length) return null;
    if (confirm !== category.id) return (
      <button className="btn" onClick={() => setConfirm(category.id)}>
        {closing ? 'Close voting' : 'Publish winners'}
      </button>
    );
    return (
      <>
        <p className="basis-full text-sm text-warm">
          {closing ? 'Closing fixes the tally permanently. Winners remain private.'
            : 'This makes the winners public. Publication is permanent.'}
        </p>
        <button className="btn" onClick={() => change(closing ? 'close' : 'publish')}>
          {closing ? 'Confirm close' : 'Confirm publication'}
        </button>
        <button className="btn btn-ghost" onClick={() => setConfirm(undefined)}>Cancel</button>
      </>
    );
  }

  return (
    <>
      <PageHeader prompt="ritual.admin.awards()" title="Jury and audience awards"
        subtitle="Prepare a category, open its ballot once submissions freeze, then close voting before publishing the winners."
        back="/admin/judging/" backLabel="judging" />
      <section className="mx-auto w-full max-w-6xl space-y-6 px-6 py-10">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <Link href="/awards/" className="text-accent underline">View the ballot page</Link>
          <button className="btn btn-ghost" disabled={pending} onClick={refresh}>Refresh awards</button>
        </div>
        {error && <p role="alert" className="text-warm">{error}</p>}
        {notice && <p role="status" className="text-accent">{notice}</p>}
        {!desk ? (!error && <p>Reading categories…</p>) : (
          <div className={`grid items-start gap-10 ${canDraft ? 'lg:grid-cols-[minmax(0,1fr)_minmax(0,1.35fr)]' : ''}`}>
            {canDraft && (
              <form onSubmit={save} className="min-w-0 border border-rule-bright bg-bg-elev p-5">
                <fieldset className="min-w-0 space-y-5 text-sm" disabled={pending}>
                  <legend className="font-display text-3xl">{editing ? 'Edit category' : 'New category'}</legend>
                  <label className="block">Award title
                    <input ref={title} required maxLength={80} className={field} value={draft.title}
                      onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
                  </label>
                  <label className="block">Review criteria
                    <textarea rows={3} required maxLength={500} className={field} value={draft.criteria}
                      onChange={(e) => setDraft({ ...draft, criteria: e.target.value })} />
                  </label>
                  <fieldset className="space-y-2">
                    <legend>Who votes?</legend>
                    {(['audience', 'jury'] as const).map((electorate) => (
                      <label className="flex items-center gap-3" key={electorate}>
                        <input type="radio" name="electorate" className="accent-accent"
                          checked={draft.electorate === electorate}
                          onChange={() => setDraft({ ...draft, electorate, judge_ids: [] })} />
                        {electorate === 'jury' ? 'Assigned jury' : 'Confirmed participants'}
                      </label>
                    ))}
                  </fieldset>
                  {draft.electorate === 'jury' && (
                    <fieldset className="min-w-0 space-y-3">
                      <legend>Assign judges ({draft.judge_ids.length} selected)</legend>
                      <input type="search" className={field} placeholder="Find an account"
                        aria-label="Find a judge" value={search} onChange={(e) => setSearch(e.target.value)} />
                      <div className="max-h-48 space-y-3 overflow-y-auto">
                        {desk.judges.filter((judge) => judge.label.toLowerCase().includes(search.trim().toLowerCase()))
                          .map((judge) => (
                            <label className="flex items-center gap-3 break-all" key={judge.id}>
                              <input type="checkbox" className="accent-accent"
                                checked={draft.judge_ids.includes(judge.id)}
                                onChange={(e) => setDraft({ ...draft, judge_ids: e.target.checked
                                  ? [...draft.judge_ids, judge.id] : draft.judge_ids.filter((id) => id !== judge.id) })} />
                              {judge.label}
                            </label>
                          ))}
                      </div>
                      <p className="text-xs text-fg-muted">
                        Assign at least one active account. Judges gain access to this ballot only.
                      </p>
                    </fieldset>
                  )}
                  <p className="text-sm text-fg-muted">
                    Titles and criteria become public when voting opens. One vote per person.
                    Own-team votes are excluded. Tied leaders share the award.
                  </p>
                  <div className="flex flex-wrap gap-3">
                    <button type="submit" className="btn disabled:opacity-50"
                      disabled={draft.electorate === 'jury' && !draft.judge_ids.length}>Save draft</button>
                    {editing && <button type="button" className="btn btn-ghost" onClick={() => edit()}>Cancel edit</button>}
                  </div>
                </fieldset>
              </form>
            )}
            <div className="min-w-0 space-y-6">
              <h2 className="font-display text-3xl">Categories</h2>
              {!desk.categories.length && <p>Awards are off. A draft stays private until voting opens.</p>}
              {desk.categories.map((category) => (
                <article key={category.id} className="space-y-3 border-t border-rule-bright pt-5 [overflow-wrap:anywhere]">
                  <header className="flex flex-wrap items-baseline justify-between gap-2">
                    <h3 className="font-display text-2xl">{category.title}</h3>
                    <p className="text-sm text-primary">{states[category.state]}</p>
                  </header>
                  <p className="text-sm">{category.criteria}</p>
                  <p className="text-xs text-fg-muted">
                    {category.electorate === 'jury' ? `Assigned judges (${category.judge_ids.length})` : 'Confirmed participants'}
                    {category.state !== 'draft' && <>
                      {' · '}{category.nominee_count} {category.nominee_count === 1 ? 'nominee' : 'nominees'}
                      {' · '}{category.vote_count} {category.vote_count === 1 ? 'vote' : 'votes'}
                    </>}
                  </p>
                  {category.state === 'draft' && !canOpen && <p className="text-sm text-fg-muted">Voting opens in FROZEN.</p>}
                  {category.state === 'closed' && <p className="text-sm text-warm">Private preview</p>}
                  {['closed', 'published'].includes(category.state) && <AwardWinners winners={category.winners} />}
                  <fieldset disabled={pending} className="flex min-w-0 flex-wrap gap-3">{controls(category)}</fieldset>
                </article>
              ))}
            </div>
          </div>
        )}
      </section>
    </>
  );
}
