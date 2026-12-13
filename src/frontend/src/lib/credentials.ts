/**
 * The credential message — what the keeper sends, by hand, to each
 * approved participant. Composed client-side so the admin's own mail
 * client (mailto:) or clipboard does the delivery; the platform itself
 * never sends email.
 */

import type { PublicPreset } from './use-preset';

type MessageCopy = Pick<PublicPreset, 'credential_subject' | 'credential_intro'>;

export interface CredentialMessageInput {
  name: string;
  password: string;
  eventTitle: string;
  preset?: MessageCopy | null;
}

export function credentialSubject(eventTitle: string, preset?: MessageCopy | null): string {
  const subject = preset?.credential_subject ?? 'Your access key for {event}';
  return subject.replaceAll('{event}', () => eventTitle).replace(/[\r\n]+/g, ' ');
}

export function credentialBody({ name, password, eventTitle, preset }: CredentialMessageInput): string {
  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  const intro = preset?.credential_intro ?? "You're in — your application to {event} has been approved.";
  return [
    `Hi ${name},`,
    '',
    intro.replaceAll('{event}', () => eventTitle),
    '',
    `Your personal access key is:`,
    '',
    `    ${password}`,
    '',
    `Sign in with it here: ${origin}/signin/`,
    '',
    `The key is yours alone — it identifies you, so don't share it.`,
    `If you lose it, ask an organizer for a new one.`,
    '',
    `See you in the circle.`,
  ].join('\n');
}

export function credentialMailto(email: string, input: CredentialMessageInput): string {
  const subject = encodeURIComponent(credentialSubject(input.eventTitle, input.preset));
  const body = encodeURIComponent(credentialBody(input));
  return `mailto:${encodeURIComponent(email)}?subject=${subject}&body=${body}`;
}
