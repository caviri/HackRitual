'use client';

import { useEffect, useState } from 'react';

interface Props {
  deadline: string;
  /** Short prefix shown above the digits. e.g. "forge closes in" */
  label: string;
  /** Visual emphasis — defaults to primary. */
  tone?: 'primary' | 'warm' | 'accent' | 'muted';
}

const TONE_CLASS: Record<NonNullable<Props['tone']>, string> = {
  primary: 'text-primary',
  warm: 'text-warm',
  accent: 'text-accent',
  muted: 'text-fg-muted',
};

function pad(n: number) {
  return String(Math.max(0, Math.floor(n))).padStart(2, '0');
}

export function LiveCountdown({ deadline, label, tone = 'primary' }: Props) {
  const [now, setNow] = useState(() => Date.now());
  const remaining = Math.ceil((Date.parse(deadline) - now) / 1000);

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  if (!Number.isFinite(remaining) || remaining <= 0) return null;

  const d = Math.floor(remaining / 86400);
  const h = Math.floor((remaining % 86400) / 3600);
  const m = Math.floor((remaining % 3600) / 60);
  const s = remaining % 60;

  return (
    <div
      className="inline-flex items-baseline gap-3 font-mono tabular-nums"
      role="timer"
    >
      <span className="text-[0.68rem] uppercase tracking-widest text-fg-dim">
        {label}
      </span>
      <span className={`text-[1.1rem] ${TONE_CLASS[tone]}`}>
        {d > 0 && (
          <>
            <span>{pad(d)}</span>
            <span className="text-fg-dim mx-1">d</span>
          </>
        )}
        <span>{pad(h)}</span>
        <span className="text-fg-dim mx-1">:</span>
        <span>{pad(m)}</span>
        <span className="text-fg-dim mx-1">:</span>
        <span className="opacity-80">{pad(s)}</span>
      </span>
    </div>
  );
}
