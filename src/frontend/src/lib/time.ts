import type { EventAction, EventDTO } from './api';

export const ACTION_LABELS: Record<EventAction, string> = {
  register: 'Registration', teams: 'Team changes', propose: 'Proposals', submit: 'Submissions',
};
export const ACTIONS = Object.keys(ACTION_LABELS) as EventAction[];

/** A mapped phase can close earlier than the automatic event cutoff. In
 * manual events, the overall scheduled end is only a reference time. */
export function deadlineFor(event: EventDTO, action: EventAction): string | null {
  const window = event.action_windows?.[action];
  const end = window?.extended_until ?? window?.ends_at;
  if (event.auto_transitions && (!end || Date.parse(event.end) < Date.parse(end))) return event.end;
  return end ?? null;
}

/** An ISO instant rendered in the browser's local datetime-local input. */
export function isoToLocal(iso: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (!Number.isFinite(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Do not silently normalize a missing wall-clock hour at the DST change. */
export function localToIso(value: string, original?: string | null): string | null {
  if (!value) return null;
  if (original && isoToLocal(original) === value) return original;
  const date = new Date(value);
  if (!Number.isFinite(date.getTime()) || isoToLocal(date.toISOString()) !== value) {
    throw new RangeError('Choose a valid time in your local time zone.');
  }
  return date.toISOString();
}

export function displayInstant(iso: string) {
  return new Date(iso).toLocaleString(undefined, {
    month: 'short', day: 'numeric', year: 'numeric',
    hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
  });
}
