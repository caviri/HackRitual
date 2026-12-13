'use client';

import { useEffect, useRef, useState } from 'react';
import { PageHeader } from '../../../components/page-header';
import {
  api,
  ApiError,
  type ApplicationDTO,
  type ApplicationStatus,
  type CsvImportResultDTO,
  type CsvImportRowDTO,
} from '../../../lib/api';
import {
  credentialBody,
  credentialMailto,
  credentialSubject,
} from '../../../lib/credentials';
import { useEvent } from '../../../lib/use-stage';
import { usePreset } from '../../../lib/use-preset';
import { ApplicationReview, ExportApplications, QuestionEditor } from './questions';

type Filter = ApplicationStatus | 'all';
type ImportSummary = Omit<CsvImportResultDTO, 'created'> & { created: number };

const STATUS_TONE: Record<string, string> = {
  pending: 'text-warm',
  approved: 'text-primary',
  rejected: 'text-danger',
};

const STATUS_GLYPH: Record<string, string> = {
  pending: '▒',
  approved: '◆',
  rejected: '✕',
};

function CredentialButtons({
  name,
  email,
  password,
  eventTitle,
  waiting,
  onHide,
}: {
  name: string;
  email: string;
  password: string;
  eventTitle: string;
  waiting?: boolean;
  onHide: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [manualCopy, setManualCopy] = useState('');
  const eventPreset = usePreset();
  // A preset may promise a confirmed seat, which a waitlisted person does not have.
  const preset = waiting ? {
    credential_subject: 'Your waiting list key for {event}',
    credential_intro: 'You are on the waiting list for {event}. Sign in to check your place.',
  } : eventPreset;
  const message = { name, password, eventTitle, preset };

  async function copyMessage() {
    const body = `Subject: ${credentialSubject(eventTitle, preset)}\n\n${credentialBody(message)}`;
    try {
      await navigator.clipboard.writeText(body);
      setManualCopy('');
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setManualCopy(body);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <code className="font-mono text-[0.8rem] text-primary bg-bg-elev border border-rule px-2 py-1">
        {password}
      </code>
      <button
        type="button"
        onClick={() => void copyMessage()}
        className="btn btn-ghost !px-3 !py-1 font-mono text-[0.72rem] uppercase tracking-widest"
      >
        {copied ? '✓ copied' : '⧉ copy message'}
      </button>
      <a
        href={credentialMailto(email, message)}
        className="btn btn-ghost !px-3 !py-1 font-mono text-[0.72rem] uppercase tracking-widest"
      >
        ✉ mailto
      </a>
      <button
        type="button"
        onClick={onHide}
        className="btn btn-ghost !px-3 !py-1 font-mono text-[0.72rem] uppercase tracking-widest"
      >
        Hide key
      </button>
      {manualCopy && (
        <label className="w-full text-sm text-warm">
          Clipboard unavailable. Select and copy this message.
          <textarea
            className="mt-2 block w-full border border-rule bg-bg p-3 font-mono text-xs text-fg"
            rows={6}
            readOnly
            onFocus={(e) => e.currentTarget.select()}
            value={manualCopy}
          />
        </label>
      )}
    </div>
  );
}

export default function ApplicationsPage() {
  const [applications, setApplications] = useState<ApplicationDTO[]>([]);
  const [counts, setCounts] = useState<Record<ApplicationStatus, number>>({
    pending: 0,
    approved: 0,
    rejected: 0,
  });
  const [filter, setFilter] = useState<Filter>('pending');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { event, can } = useEvent();
  const eventTitle = event?.title || 'the event';
  const sealed = !event || !['DRAFT', 'OPEN'].includes(event.state) ||
    Boolean(event.auto_transitions && Date.now() >= Date.parse(event.end));
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<ImportSummary | null>(null);
  const [deliveries, setDeliveries] = useState<CsvImportRowDTO[]>([]);
  const deliveryPanel = useRef<HTMLElement>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);

  // Keys live only here. The regular review list never receives one.
  function showIssued(rows: CsvImportRowDTO[]) {
    if (!rows.length) return;
    const ids = new Set(rows.map((row) => row.user_id));
    setDeliveries((prev) => [...rows, ...prev.filter((row) => !ids.has(row.user_id))]);
    requestAnimationFrame(() => deliveryPanel.current?.focus());
  }

  function hideKey(userId: string) {
    setDeliveries((prev) => prev.filter((row) => row.user_id !== userId));
  }

  async function reload() {
    try {
      const res = await api.adminApplications();
      setApplications(res.applications);
      setCounts(res.counts);
    } catch (err) {
      setError(err instanceof ApiError && err.detail || 'Could not load the applications. Reload to try again.');
    }
  }

  useEffect(() => {
    void reload();
    setSelectedId(new URLSearchParams(window.location.search).get('id'));
    const clear = () => setDeliveries([]);
    window.addEventListener('pagehide', clear);
    return () => window.removeEventListener('pagehide', clear);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function decide(a: ApplicationDTO, action: 'approve' | 'reject') {
    setBusyId(a.id);
    setError(null);
    try {
      let updated: ApplicationDTO;
      if (action === 'approve') {
        const { user, ...approval } = await api.approveApplication(a.id);
        const { access_password, is_waiting, ...person } = user;
        if (!access_password) throw new Error('Missing key');
        updated = { ...approval, user: person };
        showIssued([{
          application_id: a.id, user_id: person.id, name: a.name,
          email: person.email, team: null, access_password, is_waiting,
        }]);
      } else {
        updated = await api.rejectApplication(a.id);
      }
      setApplications((prev) => prev.map((x) => (x.id === updated.id ? updated : x)));
      setCounts((prev) => ({
        ...prev,
        pending: Math.max(0, prev.pending - 1),
        [updated.status]: (prev[updated.status as ApplicationStatus] ?? 0) + 1,
      }));
    } catch (err) {
      setError(err instanceof ApiError && err.detail ||
        'The decision could not be confirmed. Reload the list and reforge any missing key.');
    } finally {
      setBusyId(null);
    }
  }

  async function reforge(a: ApplicationDTO) {
    if (!a.user) return;
    if (
      !confirm(
        `Mint a fresh access key for "${a.name}"? The old one stops working immediately.`,
      )
    )
      return;
    setBusyId(a.id);
    setError(null);
    hideKey(a.user.id);
    try {
      const updated = await api.regeneratePassword(a.user.id);
      if (!updated.access_password) throw new Error('Missing key');
      showIssued([{
        application_id: a.id, user_id: a.user.id, name: a.name, email: a.email,
        team: null, access_password: updated.access_password, is_waiting: updated.is_waiting,
      }]);
    } catch (err) {
      setError(err instanceof ApiError && err.detail ||
        'No key received. The old one may already be invalid. Reforge a new key to deliver.');
    } finally {
      setBusyId(null);
    }
  }

  async function importCsv(file: File) {
    setImporting(true);
    setError(null);
    setImportResult(null);
    try {
      const result = await api.importUsersCsv(file);
      showIssued(result.created);
      setImportResult({ created: result.created.length, skipped: result.skipped, errors: result.errors });
      await reload();
    } catch (err) {
      setError(err instanceof ApiError && err.detail ||
        'Import could not be confirmed. Reload the list and reforge any missing keys.');
    } finally {
      setImporting(false);
      if (fileInput.current) fileInput.current.value = '';
    }
  }

  const filtered = applications.filter((a) => selectedId
    ? a.id === selectedId : filter === 'all' || a.status === filter);
  const allCount = applications.length;

  return (
    <>
      <PageHeader
        prompt="ritual.admin.applications()"
        title="Applications"
        subtitle="Approve a petition and the forge mints an access key. You deliver it — copy the message or open your mail client."
        chip={`${counts.pending} awaiting`}
      />

      <section className="mx-auto w-full max-w-6xl px-6 py-8">
        {deliveries.length > 0 && (
          <section
            ref={deliveryPanel}
            tabIndex={-1}
            aria-labelledby="delivery-title"
            className="ascii-frame mb-8 scroll-mt-20 !border-primary p-5 focus:outline-none"
          >
            <h2 id="delivery-title" className="font-display italic text-2xl text-fg">
              Deliver access keys
            </h2>
            <p className="mt-1 mb-4 text-sm text-warm">
              Copy each message or open your mail client now. Keys disappear when you hide
              them, refresh or leave this page. You can reforge a lost key under Approved.
            </p>
            <ul className="divide-y divide-rule">
              {deliveries.map((row) => (
                <li key={row.user_id} className="py-3">
                  <p className="font-mono text-[0.78rem] text-fg mb-2 break-words">
                    {row.name} <span className="text-fg-muted">· {row.email}</span>
                    {row.team && <span className="text-warm"> · {row.team}</span>}
                  </p>
                  {(row.team_note || row.is_waiting) && (
                    <p className="text-warm text-sm mb-2">{row.team_note || 'On the waiting list.'}</p>
                  )}
                  <CredentialButtons
                    name={row.name}
                    email={row.email}
                    password={row.access_password}
                    eventTitle={eventTitle}
                    waiting={row.is_waiting}
                    onHide={() => hideKey(row.user_id)}
                  />
                </li>
              ))}
            </ul>
          </section>
        )}
        <QuestionEditor sealed={sealed} />
        <ExportApplications />
        {sealed && event && (
          <p className="mb-5 text-sm text-warm">The event is sealed. Existing keys can still be replaced.</p>
        )}
        {/* filter chips */}
        <div className="flex flex-wrap gap-2 mb-8 font-mono text-[0.72rem] uppercase tracking-widest">
          {(['pending', 'approved', 'rejected', 'all'] as Filter[]).map((f) => {
            const active = !selectedId && f === filter;
            const count = f === 'all' ? allCount : counts[f];
            return (
              <button
                key={f}
                type="button"
                onClick={() => {
                  if (selectedId) {
                    const url = new URL(window.location.href);
                    url.searchParams.delete('id');
                    window.history.replaceState(window.history.state, '', url);
                    setSelectedId(null);
                  }
                  setFilter(f);
                }}
                className={`border px-3 py-1.5 transition-colors ${
                  active
                    ? 'border-primary text-primary'
                    : 'border-rule text-fg-muted hover:text-fg'
                }`}
              >
                <span className={`mr-1.5 ${STATUS_TONE[f] ?? 'text-fg-muted'}`}>
                  {STATUS_GLYPH[f] ?? '◇'}
                </span>
                {f}
                <span className="text-fg-dim ml-2">{count}</span>
              </button>
            );
          })}
        </div>

        {error && (
          <p role="alert" className="ascii-frame !border-danger px-3 py-2 mb-6 font-mono text-[0.78rem] text-danger">
            ✕ {error}
          </p>
        )}

        {filtered.length === 0 ? (
          <div className="ascii-frame p-10 text-center mb-10">
            <p className="font-mono text-[0.78rem] text-fg-dim uppercase tracking-widest mb-3">
              $ applications.list({JSON.stringify(filter)}) → []
            </p>
            <p className="ritual text-fg-muted text-[1.05rem]">
              {selectedId ? 'Application not found. Select a list above.' : filter === 'pending'
                ? 'no petitions waiting for the keeper. quiet.'
                : `no applications in ${filter}.`}
            </p>
          </div>
        ) : (
          <ul className="space-y-4 mb-10">
            {filtered.map((a) => (
              <li key={a.id} className="ascii-frame p-4">
                <header className="flex flex-wrap items-baseline justify-between gap-3 mb-1.5">
                  <h2 className="font-display italic text-xl text-fg">
                    {a.name}
                  </h2>
                  <span
                    className={`font-mono text-[0.7rem] uppercase tracking-widest ${STATUS_TONE[a.status]}`}
                  >
                    {STATUS_GLYPH[a.status]} {a.status}
                    {a.source === 'import' && <span className="text-fg-dim"> · imported</span>}
                  </span>
                </header>
                <p className="font-mono text-[0.72rem] uppercase tracking-wider text-fg-dim mb-2">
                  <span className="text-fg-muted normal-case">{a.email}</span>
                  {a.team && (
                    <>
                      {' '}· team: <span className="text-warm normal-case">{a.team}</span>
                    </>
                  )}
                  {' '}· filed {new Date(a.created_at).toLocaleDateString()}
                </p>
                {a.project_interest && (
                  <p className="text-fg-muted text-[0.88rem] leading-relaxed whitespace-pre-wrap break-words mb-3">
                    {a.project_interest}
                  </p>
                )}

                <ApplicationReview row={a} />

                {a.status === 'pending' && (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={!!busyId || importing || sealed}
                      onClick={() => void decide(a, 'approve')}
                      className="btn !px-4 !py-1.5 font-mono text-[0.72rem] uppercase tracking-widest"
                    >
                      {busyId === a.id ? '…' : '◆ approve'}
                    </button>
                    <button
                      type="button"
                      disabled={!!busyId || importing}
                      onClick={() => void decide(a, 'reject')}
                      className="btn btn-ghost !px-4 !py-1.5 font-mono text-[0.72rem] uppercase tracking-widest !text-danger"
                    >
                      ✕ reject
                    </button>
                  </div>
                )}

                {a.status === 'approved' && a.user && (
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={!!busyId || importing}
                      onClick={() => void reforge(a)}
                      className="btn btn-ghost !px-3 !py-1 font-mono text-[0.72rem] uppercase tracking-widest !border-warm !text-warm"
                    >
                      {busyId === a.id ? '…' : '↺ reforge key'}
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}

        {/* CSV import */}
        <div className="ascii-frame p-5">
          <h2 className="font-display italic text-2xl text-fg mb-2">Bulk import</h2>
          <p className="text-fg-muted text-[0.88rem] leading-relaxed mb-4">
            Upload a CSV with header{' '}
            <code className="font-mono text-[0.8rem] text-warm">name,email,team,project</code>{' '}
            (team and project optional). Every valid row becomes an approved user
            with a fresh key. Team assignments depend on capacity and the team window.
          </p>
          {!sealed && event && !can('register') && (
            <p className="mb-4 text-sm text-warm">
              Public registration is closed. Importing new people records a keeper exception.
            </p>
          )}
          <input
            ref={fileInput}
            aria-label="Import applications from CSV"
            type="file"
            accept=".csv,text/csv"
            disabled={importing || !!busyId || sealed}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void importCsv(f);
            }}
            className="font-mono text-[0.78rem] text-fg-muted file:btn file:btn-ghost file:mr-4 file:font-mono file:text-[0.72rem] file:uppercase file:tracking-widest"
          />
          {importing && (
            <p className="font-mono text-[0.72rem] text-warm mt-3">▸ importing…</p>
          )}

          {importResult && (
            <div className="mt-5 space-y-4">
              <p className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-muted">
                ◆ {importResult.created} created ·{' '}
                ▒ {importResult.skipped.length} skipped ·{' '}
                ✕ {importResult.errors.length} errors
              </p>

              {importResult.skipped.length > 0 && (
                <div className="font-mono text-[0.72rem] text-fg-dim">
                  {importResult.skipped.map((s2) => (
                    <p key={`${s2.row}-${s2.email}`}>
                      ▒ row {s2.row}: {s2.email} — {s2.reason}
                    </p>
                  ))}
                </div>
              )}

              {importResult.errors.length > 0 && (
                <div className="font-mono text-[0.72rem] text-danger">
                  {importResult.errors.map((er) => (
                    <p key={er.row}>✕ row {er.row}: {er.reason}</p>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </section>
    </>
  );
}
