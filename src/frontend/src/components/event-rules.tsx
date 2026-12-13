'use client';

import Link from 'next/link';
import { useState, type FormEvent } from 'react';
import { api, type EventAction, type EventDTO, type PhaseDTO } from '../lib/api';
import { ACTIONS, ACTION_LABELS, displayInstant, isoToLocal, localToIso } from '../lib/time';
import { FormError, formError } from './event-form';

const control = 'mt-2 block w-full min-w-0 border border-rule bg-bg-elev px-3 py-2 text-fg focus:border-primary';
const phaseLabels: Record<EventAction, string> = {
  register: 'Registration phase', teams: 'Team changes phase',
  propose: 'Proposal phase', submit: 'Submission phase',
};

interface Props {
  event: EventDTO;
  phases: PhaseDTO[];
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onSaved: (updated: EventDTO) => void;
}

export function EventRules({ event, phases, busy, setBusy, onSaved }: Props) {
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<EventAction>('submit');
  const { config } = event;
  const editable = event.state === 'DRAFT' || event.state === 'OPEN';
  const assigned = config.action_phases ?? {};
  const extendable = ACTIONS.filter((action) => event.action_windows?.[action]?.ends_at);
  const action = extendable.includes(selected) ? selected : extendable[0];
  const window = event.action_windows?.[action];
  const currentEnd = window?.extended_until ?? window?.ends_at;

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy || !editable) return;
    const data = new FormData(e.currentTarget);
    const mapping: typeof assigned = {};
    for (const key of ACTIONS) {
      const phase = data.get(key);
      if (phase) mapping[key] = String(phase);
    }
    setBusy(true);
    setNote('');
    setError('');
    try {
      const updated = await api.updateEventConfig({
        event_capacity: Number(data.get('people')),
        team_capacity: Number(data.get('seats')),
        action_phases: mapping,
      });
      if (updated?.id !== event.id || !updated.config) throw new Error('Invalid settings receipt');
      onSaved(updated);
      setNote('Limits and windows saved.');
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  async function extend(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy || !editable || !currentEnd) return;
    const form = e.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setNote('');
    setError('');
    try {
      const until = localToIso(String(data.get('until')));
      const reason = String(data.get('reason')).trim();
      if (!until || Date.parse(until) <= Math.max(Date.now(), Date.parse(currentEnd))) {
        throw new RangeError('Choose a future time after the current deadline.');
      }
      if (!reason) throw new RangeError('Give a reason for the extension.');
      const updated = await api.extendWindow({ action, until, reason });
      const saved = updated?.action_windows?.[action]?.extended_until;
      if (!saved || Date.parse(saved) !== Date.parse(until)) throw new Error('Invalid extension receipt');
      onSaved(updated);
      form.reset();
      setNote(`${ACTION_LABELS[action]} extended until ${displayInstant(saved)}.`);
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="ascii-frame p-6 space-y-5">
      <h2 className="font-display italic text-2xl">Limits and activity windows</h2>
      <p className="text-fg-muted">
        Zero means unlimited. Event seats count confirmed people. Team seats count people and agents.
        When a seat opens, the first person on the waiting list moves up.
      </p>
      {!editable && <p className="text-warm">Settings are locked in {event.state}.</p>}
      <form onSubmit={save} key={JSON.stringify([config.event_capacity, config.team_capacity, assigned])}>
        <fieldset disabled={busy || !editable} className="grid min-w-0 gap-4 sm:grid-cols-2 font-mono text-[0.8rem]">
          <label>Event capacity
            <input name="people" type="number" min={0} required defaultValue={config.event_capacity ?? 0} className={control} />
          </label>
          <label>Team capacity
            <input name="seats" type="number" min={0} required defaultValue={config.team_capacity ?? 0} className={control} />
          </label>
          <p className="sm:col-span-2 text-fg-muted">
            Assign a <Link href="/admin/phases/" className="text-primary underline">phase</Link> to limit one activity.
            The event state and registration switch still apply.
          </p>
          {ACTIONS.map((key) => (
            <label key={key} className="min-w-0">{phaseLabels[key]}
              <select name={key} className={control} defaultValue={assigned[key] ?? ''}>
                <option value="">Event rules only</option>
                {assigned[key] && !phases.some((p) => p.id === assigned[key]) && (
                  <option value={assigned[key]}>Assigned phase</option>
                )}
                {phases.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
          ))}
          <button type="submit" className="btn sm:col-span-2 justify-self-start">Save limits and windows</button>
        </fieldset>
      </form>

      {currentEnd && (
        <form onSubmit={extend} className="pt-5 border-t border-rule">
          <fieldset disabled={busy || !editable} className="grid min-w-0 gap-4 sm:grid-cols-2 font-mono text-[0.8rem]">
            <legend className="mb-3 text-fg-muted">Extend one deadline · recorded in the audit log</legend>
            <label>Activity
              <select value={action} onChange={(e) => setSelected(e.target.value as EventAction)} className={control}>
                {extendable.map((key) => <option key={key} value={key}>{ACTION_LABELS[key]}</option>)}
              </select>
            </label>
            <label>Extend until
              <input type="datetime-local" name="until" required className={control}
                max={event.auto_transitions ? isoToLocal(event.end) : undefined} />
            </label>
            <p className="sm:col-span-2 text-fg-muted">Current deadline · {displayInstant(currentEnd)}</p>
            <label className="sm:col-span-2">Reason for extension
              <input name="reason" required className={control} maxLength={500} />
            </label>
            <button type="submit" className="btn sm:col-span-2 justify-self-start">Extend deadline</button>
          </fieldset>
        </form>
      )}
      <FormError message={error} />
      {note && <p role="status" className="text-primary">{note}</p>}
    </article>
  );
}
