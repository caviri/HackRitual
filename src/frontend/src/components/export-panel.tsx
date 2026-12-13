'use client';

import { useEffect, useState } from 'react';
import { api, ApiError, currentDemoStage, type EventDTO } from '../lib/api';
import {
  createExport, previewExport, type ExportMode, type ExportPreview, type ExportReceipt,
} from '../lib/exports';

function size(bytes: number) {
  if (bytes < 1024) return `${bytes} bytes`;
  return bytes < 1024 * 1024
    ? `${(bytes / 1024).toFixed(1)} KiB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MiB`;
}

const labels: Record<string, string> = {
  participants: 'Participants', teams: 'Teams', agents: 'Agents',
  submissions: 'Submissions', scores: 'Scores', audit_log: 'Log entries',
};

function ArchiveBuilder() {
  const [mode, setMode] = useState<ExportMode>('public');
  const [audit, setAudit] = useState(false);
  const [preview, setPreview] = useState<ExportPreview>();
  const [receipt, setReceipt] = useState<ExportReceipt>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const isPublic = mode === 'public';

  function reset() {
    setPreview(undefined);
    setReceipt(undefined);
    setError('');
  }

  async function prepare() {
    if (busy) return;
    setBusy(true);
    setError('');
    const options = { redaction_mode: mode, include_audit: audit };
    try {
      if (preview) setReceipt(await createExport(options));
      else setPreview(await previewExport(options));
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      setError(status === 507 ? 'Insufficient storage space. Free space before creating the ZIP.'
        : status === 409 ? 'Switch to the live event to export records.'
        : status === 401 || status === 403 ? 'Sign in as a keeper to export records.'
        : preview ? 'The server did not confirm this archive. Try again.'
        : 'Could not preview this archive. Check the connection and try again.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-w-0 space-y-4">
      <h3 className="font-display text-2xl">Build an archive</h3>
      <fieldset disabled={busy} className="min-w-0 space-y-3">
        <legend className="sr-only">Who can read this ZIP?</legend>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          {(['public', 'private'] as const).map((value) => (
            <label key={value} className="flex cursor-pointer items-center gap-2">
              <input type="radio" name="export-audience" value={value} checked={mode === value}
                className="size-4 accent-accent" onChange={() => {
                  reset();
                  // A public activity summary and the private audit log contain different fields.
                  setAudit(false);
                  setMode(value);
                }} />
              {value === 'public' ? 'Public' : 'Private'}
            </label>
          ))}
        </div>
        <p className={isPublic ? 'text-fg-muted' : 'text-warm'}>
          {isPublic
            ? 'Includes the offline showcase and public JSON records. Names and portraits follow each person’s choices.'
            : 'Keep this ZIP private. It can contain contact details, drafts, file metadata and private answers.'}
        </p>
        <label className="inline-flex cursor-pointer items-center gap-2">
          <input type="checkbox" className="size-4 accent-accent" checked={audit}
            onChange={(e) => { reset(); setAudit(e.target.checked); }} />
          Include activity log
        </label>
        {audit && <p className="text-xs text-fg-muted">
          {isPublic ? 'Selected public actions and times only.' : 'Includes account IDs and raw audit details.'}
        </p>}
      </fieldset>

      {preview && <div role={receipt ? undefined : 'status'} className="border-y border-dashed border-rule-bright py-3">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
          {Object.entries(labels).map(([key, label]) => preview.counts[key] !== undefined && (
            <div key={key} className="flex flex-wrap items-baseline justify-between gap-x-2">
              <dt>{label}</dt>
              <dd className="tabular-nums text-accent">{preview.counts[key]}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 text-xs text-fg-muted">
          About {size(Math.round(preview.estimated_size_mb * 1024 * 1024))} before compression.
          Records may change until the ZIP is created.
        </p>
      </div>}

      {error && <p role="alert" className="text-warm">{error}</p>}
      <div className="flex flex-wrap items-center gap-3">
        {receipt ? (
          <a className="btn" href={receipt.download_url} download>
            Download {mode} ZIP ({size(receipt.size_bytes)})
          </a>
        ) : (
          <button type="button" className="btn disabled:opacity-50" onClick={prepare} disabled={busy}>
            {busy ? (preview ? 'Creating…' : 'Counting…') : `${preview ? 'Create' : 'Preview'} ${mode} ZIP`}
          </button>
        )}
        {preview && <button type="button" className="text-xs underline underline-offset-4" disabled={busy}
          onClick={reset}>Start over</button>}
      </div>
      {receipt && <p role="status" className="text-xs text-fg-muted">
        ZIP ready. Save it before the server restarts.
        {isPublic ? ' Unzip and open index.html to view the showcase.' : ' Store it securely.'}
      </p>}
    </div>
  );
}

export function ExportPanel({ event }: { event: EventDTO }) {
  const [live, setLive] = useState<boolean>();
  useEffect(() => {
    if (!currentDemoStage()) setLive(true);
    else void api.health().then((report) => setLive(!!report && !report.demo_stages));
  }, []);
  useEffect(() => {
    if (window.location.hash === '#exports') document.getElementById('exports')?.scrollIntoView();
  }, [live]);

  return (
    <section id="exports" aria-labelledby="exports-heading" tabIndex={-1}
      className="scroll-mt-6 min-w-0 border border-rule-bright bg-bg-elev p-5 text-sm leading-relaxed sm:p-8 lg:col-span-2">
      <h2 id="exports-heading" className="font-display text-3xl sm:text-4xl">Event exports</h2>
      {live === false && <p className="mt-4">Switch to the live event to download its records.</p>}
      {live && <div className="mt-6 grid gap-6 sm:grid-cols-[2fr_3fr] sm:gap-8">
        <div className="space-y-4 border-b border-rule-bright pb-6 sm:border-b-0 sm:border-r sm:pb-0 sm:pr-6">
          <h3 className="font-display text-2xl">Share the showcase</h3>
          <p className="text-fg-muted">
            One public page with projects, standings and published awards. Open it offline or take the data as JSON.
          </p>
          <a href="/api/export/showcase.html" target="_blank" rel="noopener"
            className="inline-block text-accent underline underline-offset-4">
            Preview showcase <span aria-hidden>↗</span>
          </a>
          <div className="flex flex-wrap gap-2">
            <a href="/api/export/showcase.html?dl=1" download className="btn">Save HTML</a>
            <a href="/api/export/showcase.json" download className="btn btn-ghost">Save JSON</a>
          </div>
        </div>
        <ArchiveBuilder />
      </div>}
      {live && (event.state === 'FINAL' || event.state === 'ARCHIVED') && (
        <div className="mt-6 border-t border-rule-bright pt-5">
          <h3 className="font-display text-2xl">Private final record</h3>
          <p className="my-3 text-fg-muted">
            Includes the database, private files and audit log. Limit access to keepers.
            Use Recovery snapshots for a restorable copy.
          </p>
          <a href="/api/export.zip" className="text-warm underline underline-offset-4" download>
            Download private final record
          </a>
        </div>
      )}
    </section>
  );
}
