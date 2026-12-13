'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { PageHeader } from '../../../components/page-header';
import { api, type ProjectDTO } from '../../../lib/api';
import {
  ActionNotice, FormError, IdentityPicker, useCreate, useIdentity,
} from '../../../components/event-form';

export default function NewSubmissionPage() {
  const identity = useIdentity();
  const { participant } = identity;
  const [projects, setProjects] = useState<ProjectDTO[]>([]);
  const [projectId, setProjectId] = useState('');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [result, setResult] = useState('');
  const [loaded, setLoaded] = useState(false);
  const { busy, disabled, error, receipt: created, retry, submit } = useCreate(
    'submit', api.createSubmission, participant && projectId ? {
      project_id: projectId,
      participant_id: participant.id,
      title: title || undefined,
      description: description || undefined,
      result: result || undefined,
    } : null,
  );

  function loadProjects() {
    setLoaded(false);
    void api.projects().then((projects) => {
      const eligible = projects.filter((p) => p.status !== 'rejected');
      setProjects(eligible);
      setProjectId(eligible[0]?.id ?? '');
      setLoaded(true);
    });
  }

  useEffect(loadProjects, []);

  if (created) {
    return (
      <>
        <PageHeader
          prompt="ritual.submission.drafted()"
          title="Draft saved."
          subtitle="Open the draft to attach evidence and seal it as final. Only sealed versions enter the standings."
        />
        <section className="mx-auto w-full max-w-2xl px-6 py-12">
          <div className="ascii-frame p-6 mb-6 font-mono text-[0.85rem]">
            <p className="text-primary mb-2">▸ draft · version {created.version} · {participant?.display_name}</p>
            <p className="text-fg mb-2">{projects.find((p) => p.id === created.project_id)?.title}</p>
            <p className="text-fg-muted break-all">receipt · {created.id}</p>
          </div>
          <div className="flex flex-wrap gap-3">
            <Link href={`/submission/?id=${created.id}`} className="btn">
              ▸ open draft
            </Link>
            <Link href="/submissions/" className="btn btn-ghost">
              all submissions
            </Link>
          </div>
        </section>
      </>
    );
  }

  return (
    <>
      <PageHeader
        prompt="ritual.submission.offer()"
        title="Start a draft."
        subtitle="Choose a project and save a draft. Seal it as final before the forge closes to enter the standings."
        back="/submissions/"
        backLabel="all submissions"
      />

      <section className="mx-auto w-full max-w-2xl px-6 py-12">
        <form onSubmit={submit} className="space-y-6">
          <ActionNotice action="submit" />
          <fieldset disabled={busy} className="min-w-0 space-y-6">
            <IdentityPicker identity={identity} />
            <fieldset>
              <legend className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim mb-2">
                project
              </legend>
              {projects.length === 0 ? (
                <p className="font-mono text-[0.72rem] text-fg-dim">
                  {loaded ? (
                    <>No projects available. <button type="button" onClick={loadProjects} className="underline">Reload projects</button></>
                  ) : 'Loading projects…'}
                </p>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {projects.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      aria-pressed={projectId === p.id}
                      onClick={() => setProjectId(p.id)}
                      className={`border px-3 py-1.5 font-mono text-[0.78rem] transition-colors ${
                        projectId === p.id
                          ? 'border-primary text-primary'
                          : 'border-rule text-fg-muted hover:text-fg'
                      }`}
                    >
                      ◆ {p.title} · {p.status}
                    </button>
                  ))}
                </div>
              )}
            </fieldset>

            <label className="block">
              <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
                title <span className="text-fg-dim normal-case">(optional)</span>
              </span>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="first working slice"
                className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-3 outline-none focus:border-primary focus:shadow-[0_0_0_3px_var(--primary-glow)] transition-shadow"
              />
            </label>

            <label className="block">
              <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
                description <span className="text-fg-dim normal-case">(optional)</span>
              </span>
              <textarea
                rows={5}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="What you built, what works, what's next…"
                className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-3 outline-none focus:border-primary focus:shadow-[0_0_0_3px_var(--primary-glow)] transition-shadow resize-y"
              />
            </label>

            <label className="block">
              <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
                result <span className="text-fg-dim normal-case">(optional — a link, a demo url, a one-line outcome)</span>
              </span>
              <input
                type="text"
                value={result}
                onChange={(e) => setResult(e.target.value)}
                placeholder="https://… or 'reduced latency 40%'"
                className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-3 outline-none focus:border-primary focus:shadow-[0_0_0_3px_var(--primary-glow)] transition-shadow"
              />
            </label>

          </fieldset>
          <FormError message={error} />

          <div className="flex items-center gap-3 pt-4 border-t border-rule">
            <button type="submit" className="btn" disabled={disabled}>
              {busy ? 'saving…' : retry ? 'retry draft →' : 'save draft →'}
            </button>
            <Link
              href="/submissions/"
              className="font-mono text-[0.78rem] text-fg-muted hover:text-fg uppercase tracking-widest"
            >
              ← cancel
            </Link>
          </div>
        </form>
      </section>
    </>
  );
}
