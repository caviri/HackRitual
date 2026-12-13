'use client';

import { useEffect, useState } from 'react';
import { STATIC_DEMO } from '../lib/api';
import { applicationForm, type Answer, type ApplicationQuestion } from '../lib/application-form';

const control = 'mt-2 block w-full border border-rule bg-bg-elev px-3 py-3 font-mono text-fg focus:border-primary';
const label = 'block font-mono text-[0.8rem] text-fg-muted break-words';

export function useApplicationFields() {
  const [questions, setQuestions] = useState<ApplicationQuestion[]>();
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [answers, setAnswers] = useState<Record<string, Answer>>({});
  const [skills, setSkills] = useState('');
  const [interests, setInterests] = useState('');
  const [profile, setProfile] = useState(false);
  const [portrait, setPortrait] = useState(false);

  async function refresh() {
    setFailed(false);
    // Keep the last valid snapshot for comparison if a refresh has to be retried.
    setLoading(true);
    try {
      const next = STATIC_DEMO ? [] : await applicationForm.questions();
      if (!Array.isArray(next)) throw new Error('Missing question list');
      // Preserve only answers to unchanged questions across form revisions.
      if (questions) {
        const retained = next.filter((q) =>
          questions.some((old) => JSON.stringify(old) === JSON.stringify(q)),
        );
        setAnswers((previous) => Object.fromEntries(
          Object.entries(previous).filter(([id]) => retained.some((q) => q.id === id)),
        ));
      }
      setQuestions(next);
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { void refresh(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  function change(id: string, value: Answer) {
    setAnswers((previous) => {
      const next = { ...previous };
      if (value === '' || (Array.isArray(value) && !value.length)) delete next[id];
      else next[id] = value;
      return next;
    });
  }

  return {
    failed, refresh, change, skills, setSkills, interests, setInterests, setProfile, setPortrait,
    payload: {
      presented_questions: loading || failed ? undefined : questions,
      answers,
      skills: skills.split(',').map((s) => s.trim()).filter(Boolean),
      ranked_project_interests: interests.split('\n').map((s) => s.trim()).filter(Boolean),
      publish_profile: profile,
      publish_portrait: portrait,
    },
  };
}

function QuestionField({ question, value, onChange }: {
  question: ApplicationQuestion;
  value?: Answer;
  onChange: (answer: Answer) => void;
}) {
  const { type, options, required } = question;
  const title = question.label + (required ? ' (required)' : ' (optional)');
  if (type === 'multiple_choice') {
    const selected = Array.isArray(value) ? value : [];
    return (
      <fieldset className="space-y-2">
        <legend className={label}>{title}</legend>
        {options.map((option, index) => (
          <label key={option} className="flex items-baseline gap-2 text-sm break-words">
            <input
              type="checkbox"
              checked={selected.includes(option)}
              required={required && !selected.length && index === 0}
              onChange={(e) => onChange(e.target.checked
                ? [...selected, option] : selected.filter((s) => s !== option))}
            />
            {option}
          </label>
        ))}
      </fieldset>
    );
  }
  const common = { className: control, required, value: String(value ?? '') };
  return (
    <label className={label}>
      {title}
      {type === 'boolean' || type === 'single_choice' ? (
        <select {...common} onChange={(e) => {
          const choice = e.target.value;
          onChange(type === 'boolean' && choice ? choice === 'true' : choice);
        }}>
          <option value="">Choose…</option>
          {type === 'boolean' ? (
            <><option value="true">Yes</option><option value="false">No</option></>
          ) : options.map((option) => <option key={option}>{option}</option>)}
        </select>
      ) : type === 'long_text' ? (
        <textarea {...common} rows={4} maxLength={2000} onChange={(e) => onChange(e.target.value)} />
      ) : type === 'number' ? (
        <input {...common} type="number" step="any" onChange={(e) =>
          onChange(e.target.value === '' ? '' : e.target.valueAsNumber)} />
      ) : (
        <input {...common} maxLength={200} onChange={(e) => onChange(e.target.value)} />
      )}
    </label>
  );
}

export function ApplicationFields({ fields, busy, error, clearError }: {
  fields: ReturnType<typeof useApplicationFields>;
  busy: boolean;
  error?: string;
  clearError: () => void;
}) {
  const { presented_questions: questions, answers } = fields.payload;
  return (
    <fieldset className="min-w-0 space-y-4" disabled={busy}>
      {fields.failed ? (
        <p role="alert" className="text-sm text-warm">
          Could not load the application questions.{' '}
          <button type="button" className="underline" onClick={fields.refresh}>Retry</button>
        </p>
      ) : !questions ? (
        <p className="text-sm text-fg-muted">Loading questions…</p>
      ) : questions.map((q) => (
        <QuestionField key={q.id} question={q} value={answers[q.id]}
          onChange={(value) => fields.change(q.id, value)} />
      ))}
      {questions && error?.includes('questions changed') && (
        <button type="button" className="btn btn-ghost"
          onClick={() => { clearError(); void fields.refresh(); }}>
          Refresh questions
        </button>
      )}
      <details className="border-y border-rule py-3">
        <summary className="cursor-pointer text-sm text-fg-muted">Skills and project preferences</summary>
        <div className="space-y-4 pt-4">
          <label className={label}>
            Skills, separated by commas (up to 20)
            <input className={control} value={fields.skills} placeholder="Design, Rust"
              onChange={(e) => fields.setSkills(e.target.value)} />
          </label>
          <label className={label}>
            Ranked project interests (one per line, first choice first, up to 10)
            <textarea className={control} rows={3} value={fields.interests}
              onChange={(e) => fields.setInterests(e.target.value)} />
          </label>
        </div>
      </details>
      <fieldset className="space-y-2 text-sm text-fg-muted">
        <legend>Public event pages and archives (optional)</legend>
        <label className="flex items-baseline gap-2">
          <input type="checkbox" checked={fields.payload.publish_profile}
            onChange={(e) => fields.setProfile(e.target.checked)} />
          Publish my profile
        </label>
        <label className="flex items-baseline gap-2">
          <input type="checkbox" checked={fields.payload.publish_portrait}
            onChange={(e) => fields.setPortrait(e.target.checked)} />
          Publish my portrait
        </label>
      </fieldset>
    </fieldset>
  );
}
