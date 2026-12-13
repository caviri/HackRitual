'use client';

import Link from 'next/link';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { PageHeader } from '../../../components/page-header';
import { FormError, formError } from '../../../components/event-form';
import { api, type AdminRosterDTO } from '../../../lib/api';
import { useEvent } from '../../../lib/use-stage';

const filters = {
  confirmed: 'Confirmed people', waiting: 'Waiting people', teams: 'Teams', agents: 'Agents',
};

type Entry = AdminRosterDTO['entries'][number];
type Change =
  | { action: 'drop' | 'reinstate'; row: Entry }
  | { action: 'move' | 'transfer'; row: Entry; member: Entry['members'][number] };

function ConfirmChange({ change, entries, cancel, saved }: {
  change: Change;
  entries: Entry[];
  cancel: () => void;
  saved: (note: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const { action, row } = change;
  const name = 'member' in change
    ? change.member.display_name ?? change.member.email ?? 'member'
    : row.display_name;
  const destinations = entries.filter((entry) => entry.type === 'team' && entry.status === 'active' &&
    entry.id !== row.id && 'member' in change && !entry.members.some((m) => m.user_id === change.member.user_id));

  useEffect(() => { dialog.current?.showModal(); }, []);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const data = new FormData(e.currentTarget);
    const reason = String(data.get('reason') ?? '').trim();
    if (action !== 'transfer' && !reason) {
      setError('Give a reason for this change.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      if (change.action === 'move') {
        const id = String(data.get('team'));
        const receipt = await api.moveMember(change.member.member_id, id, reason);
        if (receipt?.team_id !== id || receipt.member_id !== change.member.member_id) throw new Error('Invalid move receipt');
        saved(`${name} moved to ${destinations.find((d) => d.id === id)?.display_name}.`);
      } else if (change.action === 'transfer') {
        const receipt = await api.transferCaptain(row.id, change.member.member_id);
        if (receipt?.status !== 'success') throw new Error('Invalid transfer receipt');
        saved(`${name} is now captain of ${row.display_name}.`);
      } else {
        const receipt = await api.attendance(row.id, change.action, reason);
        if (receipt?.status !== (action === 'drop' ? 'disabled' : 'active')) throw new Error('Invalid attendance receipt');
        saved(`${name} · ${action === 'drop' ? 'dropped' : receipt.is_waiting ? 'waiting' : 'confirmed'}`);
      }
    } catch (err) {
      setError(formError(err));
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialog} aria-labelledby="change-title" className="w-[min(30rem,92vw)] bg-bg-elev text-fg border border-rule p-6 backdrop:bg-black/70"
      onCancel={(e) => { e.preventDefault(); if (!busy) cancel(); }}>
      <form onSubmit={submit} className="space-y-5">
        <h2 id="change-title" className="font-display italic text-2xl">
          {action === 'drop' ? `Drop ${name}?` : action === 'reinstate' ? `Reinstate ${name}?`
            : action === 'move' ? `Move ${name} from ${row.display_name}?` : `Make ${name} captain of ${row.display_name}?`}
        </h2>
        {action === 'drop' && (
          <p>Dropping a person ends their memberships. An available seat goes to the first person waiting.</p>
        )}
        {action === 'reinstate' && <p>If the event is full, they join the end of the waiting list.</p>}
        {action === 'move' && (
          <label className="block font-mono text-sm">Destination team
            <select name="team" required disabled={busy} className="block mt-2 bg-bg border border-rule px-3 py-2 w-full">
              <option value="">Choose a team</option>
              {destinations.map((team) => <option key={team.id} value={team.id}>{team.display_name}</option>)}
            </select>
            {!destinations.length && <span>No other teams available.</span>}
          </label>
        )}
        {action !== 'transfer' && (
          <label className="block font-mono text-sm">Reason for change
            <input name="reason" required maxLength={500} disabled={busy} className="mt-2 w-full block bg-bg border border-rule px-3 py-2" />
          </label>
        )}
        <FormError message={error} />
        <div className="flex flex-wrap gap-3">
          <button type="button" disabled={busy} className="btn btn-ghost" onClick={cancel}>Cancel</button>
          <button type="submit" disabled={busy || (action === 'move' && !destinations.length)} className="btn">
            Confirm {action}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export default function RosterPage() {
  const { event, can } = useEvent();
  const attendanceOpen = event && ['DRAFT', 'OPEN'].includes(event.state) &&
    (!event.auto_transitions || Date.now() < Date.parse(event.end));
  const [change, setChange] = useState<Change>();
  const [note, setNote] = useState('');
  const [roster, setRoster] = useState<AdminRosterDTO>();
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const [missing, setMissing] = useState(false);

  function load() {
    setFailed(false);
    setRoster(undefined);
    void api.adminRoster().then(setRoster).catch(() => setFailed(true));
  }
  useEffect(load, []);

  const needle = query.trim().toLowerCase();
  const rows = (roster?.entries ?? []).filter((row) => {
    if (filter !== 'all' && row.status !== 'active') return false;
    if (missing && (row.type !== 'team' || row.final_count !== 0)) return false;
    const group = row.type === 'human' ? row.is_waiting ? 'waiting' : 'confirmed'
      : row.type === 'team' ? 'teams' : 'agents';
    if (filter !== 'all' && group !== filter) return false;
    return [row.display_name, row.status, ...row.members.flatMap((m) => [
      m.display_name, m.email, m.role_in_team, m.application_status,
    ])].some((value) => value?.toLowerCase().includes(needle));
  });

  return (
    <>
      <PageHeader
        prompt="ritual.admin.roster()"
        title="Roster and hand-ins"
        subtitle="Search the private roster by participant, team, email or petition status."
        chip={roster ? `${rows.length} of ${roster.entries.length}` : undefined}
      />
      <section className="mx-auto w-full max-w-6xl px-6 py-10 space-y-6">
        {note && <p role="status" className="text-primary">{note}</p>}
        {change && roster && (
          <ConfirmChange change={change} entries={roster.entries} cancel={() => setChange(undefined)}
            saved={(message) => {
              setNote(message);
              setChange(undefined);
              load();
            }}
          />
        )}
        {failed ? (
          <p role="alert">The roster could not be loaded. <button className="underline" onClick={load}>Retry</button></p>
        ) : !roster ? (
          <p>Reading the roster…</p>
        ) : (
          <>
            <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {(Object.keys(filters) as (keyof typeof filters)[]).map((key) => (
                <li key={key} className="ascii-frame p-4">
                  <p className="font-mono uppercase tracking-wider text-[0.7rem] text-fg-muted">{filters[key]}</p>
                  <span className="font-display italic text-primary text-3xl tabular-nums">{roster.totals[key]}</span>
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap items-center gap-4 font-mono text-[0.82rem]">
              <input type="search" aria-label="Search roster" placeholder="Search roster" value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="min-w-0 flex-1 basis-56 border border-rule bg-bg-elev px-3 py-2" />
              <select aria-label="Participant group" value={filter} disabled={missing}
                className="border border-rule bg-bg-elev px-3 py-2" onChange={(e) => setFilter(e.target.value)}>
                <option value="all">All participants</option>
                {Object.entries(filters).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={missing} onChange={(e) => {
                  setMissing(e.target.checked);
                  setFilter(e.target.checked ? 'teams' : 'all');
                }} />
                Teams missing a final
              </label>
              <button className="btn btn-ghost" type="button" onClick={load}>Refresh</button>
            </div>
            {!rows.length ? <p>No participants match these filters.</p> : (
              <div className="ascii-frame overflow-x-auto">
                <table className="w-full text-left font-mono text-[0.8rem]">
                  <thead className="bg-bg-elev uppercase tracking-wider text-[0.7rem] text-fg-dim">
                    <tr>
                      <th className="p-4">Participant</th>
                      <th className="p-4">Members and petitions</th>
                      <th className="p-4">Hand-ins</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <tr className="border-t border-rule align-top" key={row.id}>
                        <th scope="row" className="p-4 font-normal">
                          {row.status === 'active' && !row.is_waiting ? (
                            <Link className="text-primary hover:underline" href={`/${row.type === 'team' ? 'team' : 'participant'}/?id=${row.id}`}>
                              {row.display_name}
                            </Link>
                          ) : row.display_name}
                          <p className="text-fg-muted">{row.type} · {row.is_waiting ? 'waiting' : row.status}</p>
                          {attendanceOpen && row.type === 'human' && row.status !== 'banned' && (
                            <button type="button" className="text-warm underline mt-2" onClick={() =>
                              setChange({ action: row.status === 'active' ? 'drop' : 'reinstate', row })}>
                              {row.status === 'active' ? 'Drop' : 'Reinstate'}
                            </button>
                          )}
                        </th>
                        <td className="p-4">
                          <ul className="space-y-2">
                            {row.members.map((member, i) => (
                              <li key={member.member_id ?? i}>
                                {member.display_name ?? '—'} {member.role_in_team && `· ${member.role_in_team}`}
                                <p className="text-fg-muted break-all">
                                  {member.email}{' '}
                                  {member.application_status && (
                                    <Link className="text-warm underline"
                                      href={member.application_id ? `/admin/applications/?id=${member.application_id}` : '/admin/applications/'}>
                                      {member.application_status}
                                    </Link>
                                  )}
                                </p>
                                {can('teams') && row.type === 'team' && row.status === 'active' &&
                                  member.user_id && member.role_in_team === 'member' && (
                                  <div className="flex flex-wrap gap-x-3 mt-1 text-primary">
                                    <button className="underline" type="button"
                                      aria-label={`Move ${member.display_name ?? member.email}`}
                                      onClick={() => setChange({ action: 'move', row, member })}>Move</button>
                                    <button className="underline" type="button"
                                      aria-label={`Make ${member.display_name ?? member.email} captain`}
                                      onClick={() => setChange({ action: 'transfer', row, member })}>Make captain</button>
                                  </div>
                                )}
                              </li>
                            ))}
                          </ul>
                        </td>
                        <td className="p-4 whitespace-nowrap tabular-nums">
                          <p className={row.final_count ? 'text-primary' : 'text-warm'}>
                            {row.final_count} final{row.final_count === 1 ? '' : 's'}
                          </p>
                          <p className="text-fg-muted">{row.draft_count} draft{row.draft_count === 1 ? '' : 's'}</p>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </section>
    </>
  );
}
