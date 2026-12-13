'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../lib/api';
import { backupStatus, createSnapshot, type BackupStatus } from '../lib/backups';
import { displayInstant } from '../lib/time';
import { useEvent } from '../lib/use-stage';

function age(seconds: number | null) {
  if (seconds === null) return 'No snapshot yet';
  if (seconds < 60) return 'Less than a minute ago';
  const [unit, scale] = seconds < 3600 ? ['minute', 60] as const
    : seconds < 86400 ? ['hour', 3600] as const : ['day', 86400] as const;
  const count = Math.floor(seconds / scale);
  return `${count} ${unit}${count === 1 ? '' : 's'} ago`;
}

function size(bytes: number) {
  return bytes < 1024 * 1024
    ? `${Math.ceil(bytes / 1024)} KiB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MiB`;
}

export function BackupPanel() {
  const { event } = useEvent();
  const [report, setReport] = useState<BackupStatus>();
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [readError, setReadError] = useState('');
  const [pending, setPending] = useState(false);
  const revision = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++revision.current;
    try {
      const status = await backupStatus();
      if (revision.current === request) {
        setReport(status);
        setReadError('');
      }
    } catch (failure) {
      if (revision.current === request) {
        setReadError(failure instanceof ApiError && failure.status === 409
          ? 'Switch to the live event to manage snapshots.'
          : 'Could not check current snapshots. Refresh to try again.');
      }
    }
  }, []);

  useEffect(() => {
    if (pending) return;
    void refresh();
    const update = () => { if (!document.hidden) void refresh(); };
    const timer = setInterval(update, 60_000);
    window.addEventListener('focus', update);
    return () => {
      ++revision.current;
      clearInterval(timer);
      window.removeEventListener('focus', update);
    };
  }, [pending, refresh]);

  async function create() {
    if (!report || pending) return;
    setPending(true);
    setError('');
    setNotice('');
    try {
      const file = await createSnapshot();
      setReport({ ...report, age_seconds: 0, backups: [file, ...report.backups].slice(0, report.retention) });
      setNotice('Snapshot verified. Download a copy to a separate volume.');
    } catch (failure) {
      setError(failure instanceof ApiError && failure.status === 507
        ? 'Insufficient storage space. Free space before retrying.'
        : failure instanceof ApiError && failure.detail
          ? failure.detail
          : 'The server did not confirm a snapshot. Refresh the list before retrying.');
    } finally {
      setPending(false);
    }
  }

  const latest = report?.backups[0];
  const automatic = report?.scheduled && event && ['DRAFT', 'OPEN', 'FROZEN'].includes(event.state);
  const overdue = automatic && report.age_seconds !== null && report.age_seconds > report.interval_minutes * 60 + 60;

  return (
    <section aria-labelledby="snapshots-heading" className="min-w-0 space-y-4 border border-rule-bright bg-bg-elev p-5 text-sm">
      <h2 id="snapshots-heading" className="font-display text-2xl">Recovery snapshots</h2>
      {report && (
        <>
          <div>
            <p className={overdue ? 'text-warm' : 'text-accent'}>
              {overdue && 'Overdue · '}{age(report.age_seconds)}
            </p>
            {latest && <time dateTime={latest.created_at} className="text-xs text-fg-muted">
              {displayInstant(latest.created_at)}
            </time>}
          </div>
          <p className="text-xs leading-relaxed text-fg-muted">
            {automatic ? `Every ${report.interval_minutes} minute${report.interval_minutes === 1 ? '' : 's'}` : 'Manual only'}.
            {' '}Keep the latest {report.retention} {report.retention === 1 ? 'snapshot' : 'snapshots'}.
          </p>
          <p className="text-xs leading-relaxed">Private ZIP with accounts, submissions and files. Keep the access-key secret separately.</p>
        </>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn disabled:opacity-50" onClick={create} disabled={!report || pending}>
          {pending ? 'Verifying…' : 'Create snapshot'}
        </button>
        <button type="button" className="btn btn-ghost" onClick={() => {
          setNotice('');
          setError('');
          void refresh();
        }} disabled={pending}>Refresh list</button>
      </div>
      {(error || readError) && <p role="alert" className="text-warm">{error || readError}</p>}
      {notice && <p role="status" className="text-accent">{notice}</p>}
      {latest && <a href={latest.download_url} download className="block text-accent underline underline-offset-4">
        Download latest ({size(latest.size_bytes)})
      </a>}
      {report && report.backups.length > 1 && (
        <details>
          <summary className="cursor-pointer text-xs text-fg-muted">Earlier snapshots ({report.backups.length - 1})</summary>
          <ul className="mt-3 space-y-3 text-xs">
            {report.backups.slice(1).map((file) => (
              <li key={file.name}>
                <a href={file.download_url} download className="text-accent underline underline-offset-4">
                  {displayInstant(file.created_at)} ({size(file.size_bytes)})
                </a>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
