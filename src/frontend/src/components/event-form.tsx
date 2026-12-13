'use client';

import { useEffect, useRef, useState, type FormEvent } from 'react';
import {
  api, ApiError, STATIC_DEMO, type EventAction, type MeDTO,
} from '../lib/api';
import { useEvent } from '../lib/use-stage';
import { deadlineFor, displayInstant } from '../lib/time';

const CLOSED: Record<EventAction, string> = {
  register: 'Registration is closed. Existing keys still work.',
  teams: 'Team membership is closed.',
  propose: 'Proposals are closed.',
  submit: 'Submissions are closed. Changes and hand-ins are paused.',
};

export function ActionNotice({ action }: { action: EventAction }) {
  const { event, can, refresh } = useEvent();
  if (STATIC_DEMO) return <p className="text-warm">Static demo. This form cannot save changes.</p>;
  if (event === undefined) return <p className="text-fg-muted">Checking the event…</p>;
  if (event === null) {
    return (
      <p role="alert" className="text-warm">
        Could not check the event.{' '}
        <button type="button" className="underline" onClick={refresh}>Retry</button>
      </p>
    );
  }
  const window = event.action_windows?.[action];
  const deadline = deadlineFor(event, action);
  if (!can(action)) {
    return (
      <p role="status" className="text-warm">
        {CLOSED[action]}
        {window?.starts_at && Date.parse(window.starts_at) > Date.now() &&
          ` Scheduled start ${displayInstant(window.starts_at)}.`}
      </p>
    );
  }
  if (action !== 'submit' && !window) return null;
  return (
    <p className="font-mono text-[0.78rem] text-fg-muted">
      {deadline ? window?.extended_until ? 'Extended until ' : action === 'submit' ? 'Hand in by ' : 'Open until '
        : 'The keeper closes this window. Scheduled end '}
      <time dateTime={deadline ?? event.end}>{displayInstant(deadline ?? event.end)}</time>
    </p>
  );
}

export function formError(error: unknown) {
  if (error instanceof RangeError) return error.message;
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Sign in first. Open the sign-in page in a new tab to keep these inputs.';
    if (error.status === 429) return error.detail ?? 'Too many requests. Wait a moment, then retry.';
    if (error.status < 500 && error.detail) return error.detail;
  }
  return 'No receipt came back. Retry with the same details to check the original save.';
}

/** Keep keys local to this form. Retrying identical content must recover the
 * same receipt, even if the event closed while the response was in flight. */
export function useCreate<Input, Receipt>(
  action: EventAction,
  send: (input: Input, key: string) => Promise<Receipt>,
  input: Input | null,
) {
  const { can, refresh } = useEvent();
  const attempts = useRef(new Map<string, { key: string; unconfirmed: boolean }>());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [receipt, setReceipt] = useState<Receipt>();
  const body = JSON.stringify(input);
  const retry = attempts.current.get(body)?.unconfirmed ?? false;
  const disabled = busy || !input || (!can(action) && !retry);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (disabled || !input || (!can(action) && !retry)) return;
    // getRandomValues is available over HTTP on a local event network.
    const attempt = attempts.current.get(body) ?? {
      key: crypto.getRandomValues(new Uint32Array(4)).join('-'),
      unconfirmed: false,
    };
    attempts.current.set(body, attempt);
    setBusy(true);
    setError(undefined);
    try {
      setReceipt(await send(input, attempt.key));
      attempts.current.clear();
    } catch (e) {
      // A later rejection (e.g. throttling) cannot rule out that a previous
      // attempt committed. Keep the key until the server returns a receipt.
      if (!(e instanceof ApiError) || ![400, 401, 403, 409, 422, 429].includes(e.status)) {
        attempt.unconfirmed = true;
      }
      if (e instanceof ApiError && [400, 409].includes(e.status)) void refresh();
      setError(formError(e));
    } finally {
      setBusy(false);
    }
  }

  return { busy, disabled, error, clearError: () => setError(undefined), receipt, retry, submit };
}

export function FormError({ message }: { message?: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="ascii-frame !border-danger px-3 py-2 font-mono text-[0.78rem] text-danger">
      {message}
    </p>
  );
}

export function memberships(me: MeDTO | null | undefined) {
  return me?.participants ?? (me?.participant ? [me.participant] : []);
}

export function useIdentity() {
  const [me, setMe] = useState<MeDTO | null>();
  const [selected, setSelected] = useState('');
  function load() {
    setMe(undefined);
    void api.me().then(setMe);
  }
  useEffect(load, []);
  const choices = memberships(me).filter((p) => p.status === 'active' && !p.is_waiting);
  const participant = choices.length === 1 ? choices[0] : choices.find((p) => p.id === selected);
  return { choices, participant, setSelected, loading: me === undefined, waiting: me?.participant?.is_waiting, load };
}

export function IdentityPicker({ identity }: { identity: ReturnType<typeof useIdentity> }) {
  if (identity.loading) return <p>Reading your memberships…</p>;
  if (!identity.choices.length) {
    if (identity.waiting) {
      return (
        <p className="text-warm">
          You’re on the waiting list. A confirmed seat is required.{' '}
          <button type="button" className="underline" onClick={identity.load}>Check again</button>
        </p>
      );
    }
    return (
      <p className="text-warm">
        No active profile found.{' '}
        <a href="/signin/" target="_blank" rel="noopener" className="underline">Sign in from another tab</a>
        {' '}and <button type="button" className="underline" onClick={identity.load}>reload memberships</button>.
      </p>
    );
  }
  return (
    <fieldset>
      <legend className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim mb-2">
        represent
      </legend>
      <div className="flex flex-wrap gap-2">
        {identity.choices.map((p) => (
          <label key={p.id} className="inline-flex items-center gap-2 border border-rule px-3 py-2 font-mono text-[0.8rem]">
            <input
              type="radio" name="participant" required value={p.id}
              checked={identity.participant?.id === p.id}
              onChange={() => identity.setSelected(p.id)}
            />
            {p.display_name} · {p.type === 'human' ? 'solo' : p.type}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
