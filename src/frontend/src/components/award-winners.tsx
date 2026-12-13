import Link from 'next/link';
import type { Nominee } from '../lib/awards';

export function AwardWinners({ winners }: { winners: Nominee[] }) {
  if (!winners.length) return <p className="text-sm text-fg-muted">No eligible winner to display.</p>;
  return (
    <div className="space-y-2 border-l-2 border-accent pl-4">
      <p className="text-xs text-accent">{winners.length === 1 ? 'Winner' : 'Shared award'}</p>
      <ul className="space-y-3">
        {winners.map((winner) => (
          <li key={winner.submission_id}>
            <Link href={`/submission/?id=${winner.submission_id}`}
              className="font-display text-2xl hover:underline">
              {winner.title}
            </Link>
            <p className="text-sm text-fg-muted">{winner.participant}, version {winner.version}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
