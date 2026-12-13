'use client';

import { useState, type FormEvent } from 'react';
import { ApiError, type ApplicationDTO } from '../../../lib/api';
import {
  applicationForm, QUESTION_TYPES, type ApplicationQuestion, type Answer,
} from '../../../lib/application-form';

const control = 'mt-1 block w-full border border-rule bg-bg-elev p-2 text-fg focus:border-primary';
const action = 'btn btn-ghost !px-3 !py-1 font-mono text-[0.74rem]';

export function QuestionEditor({ sealed }: { sealed: boolean }) {
  const [saved, setSaved] = useState<ApplicationQuestion[]>();
  const [questions, setQuestions] = useState<ApplicationQuestion[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  function update(next: ApplicationQuestion[]) {
    setMessage('');
    setQuestions(next);
  }

  function change(id: string, patch: Partial<ApplicationQuestion>) {
    update(questions.map((q) => q.id === id ? { ...q, ...patch } : q));
  }

  function add() {
    const id = 'q' + crypto.getRandomValues(new Uint32Array(3)).join('_');
    update([...questions, { id, label: '', type: 'short_text', required: false, options: [] }]);
  }

  async function load() {
    setBusy(true);
    setError('');
    try {
      const current = await applicationForm.questions();
      setSaved(current);
      update(current);
    } catch {
      setError('Could not load questions. Reload to try again.');
    } finally {
      setBusy(false);
    }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!saved || sealed || busy) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const next = questions.map((q) => ({
        ...q, options: q.options.map((s) => s.trim()).filter(Boolean),
      }));
      const result = await applicationForm.save(next, saved);
      setSaved(result);
      setQuestions(result);
      setMessage('Questions saved. Filed answers are unchanged.');
    } catch (err) {
      setError((err instanceof ApiError && err.detail) ||
        'Save unconfirmed. Reload questions to check the current form.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="mb-5 border-y border-rule py-3" onToggle={(e) => {
      if (e.currentTarget.open && !saved && !busy) void load();
    }}>
      <summary className="cursor-pointer font-mono text-sm text-fg-muted">Application questions</summary>
      <form onSubmit={save} className="mt-4 space-y-4 text-sm text-fg-muted">
        <p>
          Add up to 20 questions. Remove them all to restore the short form.
          Earlier applications keep the exact questions each person answered.
        </p>
        {sealed && <p className="text-warm">The form is sealed.</p>}
        {error && <p role="alert" className="text-danger">{error}</p>}
        {message && <p role="status" className="text-primary">{message}</p>}
        {saved && (
          <fieldset className="min-w-0 space-y-4" disabled={busy || sealed}>
            {questions.map((q, i) => (
              <div key={q.id} className="space-y-3 border border-rule p-4">
                <div className="grid gap-3 sm:grid-cols-[1fr_13rem]">
                  <label>
                    Question {i + 1}
                    <input className={control} value={q.label} maxLength={160} required
                      onChange={(e) => change(q.id, { label: e.target.value })} />
                  </label>
                  <label>
                    Answer type
                    <select className={control} value={q.type} onChange={(e) => {
                      const type = e.target.value as ApplicationQuestion['type'];
                      change(q.id, { type, options: type.endsWith('_choice') ? q.options : [] });
                    }}>
                      {Object.entries(QUESTION_TYPES).map(([value, text]) =>
                        <option key={value} value={value}>{text}</option>)}
                    </select>
                  </label>
                </div>
                {q.type.endsWith('_choice') && (
                  <label className="block">
                    Options (2–20, one per line)
                    <textarea className={control} value={q.options.join('\n')} required rows={3}
                      onChange={(e) => change(q.id, { options: e.target.value.split('\n') })} />
                  </label>
                )}
                <div className="flex flex-wrap items-center gap-3">
                  <label className="flex items-baseline gap-2">
                    <input type="checkbox" checked={q.required}
                      onChange={(e) => change(q.id, { required: e.target.checked })} />
                    Required
                  </label>
                  <button className={action} type="button" onClick={() =>
                    update(questions.filter((other) => other.id !== q.id))}>
                    Remove question {i + 1}
                  </button>
                </div>
              </div>
            ))}
            <div className="flex flex-wrap gap-2">
              <button type="button" className={action} onClick={add} disabled={questions.length >= 20}>
                Add question
              </button>
              <button type="submit" className="btn !px-3 !py-1 text-sm">Save questions</button>
            </div>
          </fieldset>
        )}
        <button type="button" className="underline" disabled={busy} onClick={load}>
          {busy ? 'Working…' : 'Reload questions'}
        </button>
      </form>
    </details>
  );
}

function displayAnswer(value: Answer | undefined) {
  if (value === undefined) return 'No answer';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (Array.isArray(value)) return value.join(', ');
  return String(value);
}

export function ApplicationReview({ row }: { row: ApplicationDTO }) {
  return (
    <dl className="mb-4 grid gap-x-4 gap-y-1 break-words text-sm text-fg-muted sm:grid-cols-[minmax(8rem,1fr)_3fr]">
      {!!row.skills?.length && <><dt>Skills</dt><dd>{row.skills.join(', ')}</dd></>}
      {!!row.ranked_project_interests?.length && (
        <>
          <dt>Ranked interests</dt>
          <dd>
            <ol className="list-inside list-decimal">
              {row.ranked_project_interests.map((item) => <li key={item}>{item}</li>)}
            </ol>
          </dd>
        </>
      )}
      {row.question_snapshot?.map((q) => (
        <div key={q.id} className="contents">
          <dt>{q.label}</dt>
          <dd className="whitespace-pre-wrap text-fg">{displayAnswer(row.answers[q.id])}</dd>
        </div>
      ))}
      <dt>Sharing at filing</dt>
      <dd>Profile {row.publish_profile ? 'public' : 'private'} · Portrait {row.publish_portrait ? 'public' : 'private'}</dd>
    </dl>
  );
}

export function ExportApplications() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  async function download() {
    setBusy(true);
    setError(false);
    try {
      const report = await applicationForm.export();
      const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' });
      const link = document.createElement('a');
      link.download = 'applications.json';
      link.href = URL.createObjectURL(blob);
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mb-6 flex flex-wrap items-baseline gap-3 text-sm text-fg-muted">
      <button className={action} type="button" onClick={download} disabled={busy}>
        Export applications
      </button>
      <span>Private JSON · All applications, contact details and original answers.</span>
      {error && <p role="alert" className="text-danger">Export failed. Try again.</p>}
    </div>
  );
}
