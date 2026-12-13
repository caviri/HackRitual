'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { PageHeader } from '../../components/page-header';
import { ActionNotice, FormError, formError, memberships } from '../../components/event-form';
import { useEvent } from '../../lib/use-stage';
import { displayInstant } from '../../lib/time';
import {
  api,
  ApiError,
  type ImageEffect,
  type MeDTO,
  type ProjectDTO,
  type ScoreDTO,
  type SubmissionDTO,
  type SubmissionFileDTO,
  type SubmissionStatus,
} from '../../lib/api';

const STATUS_GLYPH: Record<SubmissionStatus, string> = {
  draft: '▒',
  final: '◆',
  withdrawn: '✕',
};

const STATUS_TONE: Record<SubmissionStatus, string> = {
  draft: 'text-warm',
  final: 'text-primary',
  withdrawn: 'text-fg-dim line-through',
};

const STATUS_PHRASE: Record<SubmissionStatus, string> = {
  draft: 'draft · only sealed versions enter the standings',
  final: 'sealed — eligible for scoring',
  withdrawn: 'withdrawn — out of the running',
};

export default function SubmissionByQueryPage() {
  const { can, refresh } = useEvent();
  const [id, setId] = useState<string | null>(null);
  const [sub, setSub] = useState<SubmissionDTO | null | undefined>(undefined);
  const [project, setProject] = useState<ProjectDTO | null>(null);
  const [me, setMe] = useState<MeDTO | null>(null);
  const [scores, setScores] = useState<ScoreDTO[]>([]);

  // Editable form state — initialised from server on load
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [result, setResult] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);

  // Only owners and keepers can list evidence. Processed plates also have public URLs.
  const [files, setFiles] = useState<SubmissionFileDTO[]>([]);
  const [effect, setEffect] = useState<ImageEffect>('dither');
  const [uploading, setUploading] = useState(false);
  const [plateError, setPlateError] = useState<string | null>(null);

  async function loadFiles(sid: string) {
    setPlateError(null);
    try {
      setFiles(await api.submissionFiles(sid));
    } catch {
      setPlateError('Could not check attachments. Refresh the list before uploading again.');
    }
  }

  useEffect(() => {
    const u = new URL(window.location.href);
    const sid = u.searchParams.get('id');
    setId(sid);
    if (!sid) {
      setSub(null);
      return;
    }
    void (async () => {
      const [submission, myInfo] = await Promise.all([
        api.submission(sid),
        api.me(),
      ]);
      setSub(submission);
      setMe(myInfo);
      if (submission) {
        setTitle(submission.title ?? '');
        setDescription(submission.description ?? '');
        setResult(submission.result ?? '');
        if (myInfo?.role === 'admin' || memberships(myInfo).some((p) => p.id === submission.participant_id)) {
          void loadFiles(sid);
        }
        if (submission.project_id) {
          void api.project(submission.project_id).then(setProject);
        }
        if (submission.status === 'final') {
          void api.listScores(sid).then(setScores);
        }
      }
    })();
  }, []);

  if (sub === undefined) {
    return (
      <section className="mx-auto w-full max-w-2xl px-6 py-24">
        <p className="font-mono text-fg-dim">summoning…</p>
      </section>
    );
  }

  if (sub === null) {
    return (
      <section className="mx-auto w-full max-w-2xl px-6 py-24">
        <p className="prompt font-mono text-[0.78rem] text-fg-muted mb-3">
          ritual.submission({id ? JSON.stringify(id) : 'undefined'})
        </p>
        <h1 className="font-display italic text-4xl text-fg mb-3">No such submission.</h1>
        <p className="ritual text-fg-muted mb-6">
          No version with that id is on record.
        </p>
        <Link href="/submissions/" className="btn">
          ← all submissions
        </Link>
      </section>
    );
  }

  const participant = memberships(me).find((p) => p.id === sub.participant_id);
  const isOwner = !!participant;
  const ownDraft = isOwner && sub.status === 'draft';
  const canEdit = ownDraft && can('submit');
  const locked = busy || uploading;
  const edits = {
    title: title !== (sub.title ?? '') ? title : undefined,
    description: description !== (sub.description ?? '') ? description : undefined,
    result: result !== (sub.result ?? '') ? result : undefined,
  };
  const dirty = Object.values(edits).some((value) => value !== undefined);

  async function save(status?: 'final' | 'withdrawn') {
    if (!isOwner || !sub || locked || !can('submit')) return;
    if (status === 'final' && !confirm('Save the current text and seal this version as final?')) return;
    if (status === 'withdrawn' && !confirm('Withdraw this version from the standings?')) return;
    if (!can('submit')) return;
    setBusy(true);
    setError(null);
    setFlash(null);
    try {
      // Save and seal atomically. Omit untouched fields, including nulls, so
      // a teammate's intervening edit is not overwritten by a stale form.
      const updated = await api.updateSubmission(sub.id,
        status === 'withdrawn' ? { status } : { ...edits, status },
      );
      if (updated?.id !== sub.id || updated.status !== (status ?? sub.status)) {
        throw new Error('Invalid submission receipt');
      }
      setSub(updated);
      setTitle(updated.title ?? '');
      setDescription(updated.description ?? '');
      setResult(updated.result ?? '');
      setFlash(status ? `Version ${updated.version} is ${status}.` : 'Draft saved.');
      if (status === 'final') void api.listScores(sub.id).then(setScores);
      else setScores([]);
    } catch (e) {
      setError(formError(e));
      void refresh();
    } finally {
      setBusy(false);
    }
  }

  async function uploadAttachment(file: File, access: 'public' | 'private') {
    if (!sub || !canEdit || locked || !can('submit')) return;
    setUploading(true);
    setPlateError(null);
    try {
      const receipt = access === 'public'
        ? await api.uploadImage(file, sub.id, sub.participant_id, effect)
        : await api.uploadEvidence(sub.id, file);
      if (!receipt?.id || receipt.submission_id !== sub.id) throw new Error('Missing receipt');
      const list = await api.submissionFiles(sub.id);
      setFiles(list);
      if (!list.some((f) => f.id === receipt.id && f.is_public === (access === 'public'))) {
        throw new Error('Missing attachment');
      }
    } catch (e) {
      setPlateError(e instanceof ApiError && e.detail ? e.detail : 'Upload could not be confirmed. Check the files before retrying.');
      void refresh();
    } finally {
      setUploading(false);
    }
  }

  async function removePlate(f: SubmissionFileDTO) {
    if (!sub || !canEdit || locked || !can('submit')) return;
    if (!confirm(`Remove "${f.filename}" from this submission?`)) return;
    if (!can('submit')) return;
    setUploading(true);
    setPlateError(null);
    try {
      await api.deleteSubmissionFile(sub.id, f.id);
      setFiles((prev) => prev.filter((x) => x.id !== f.id));
    } catch (e) {
      setPlateError(formError(e));
      void refresh();
    } finally {
      setUploading(false);
    }
  }

  return (
    <>
      <PageHeader
        prompt={`ritual.submission(v${sub.version})`}
        title={project?.title ?? title ?? `submission #${sub.id.slice(0, 6)}`}
        subtitle={STATUS_PHRASE[sub.status]}
        chip={`v${sub.version} · ${sub.status}`}
        back={project ? `/project/?id=${sub.project_id}` : '/submissions/'}
        backLabel={project ? 'project' : 'submissions'}
      />

      <section className="mx-auto w-full max-w-5xl px-6 py-12 grid gap-10 lg:grid-cols-[1.6fr_1fr]">
        {/* MAIN — form or readonly */}
        <div className="space-y-6">
          {isOwner && <ActionNotice action="submit" />}
          <FormError message={error} />
          {flash && !dirty && <p role="status" className="font-mono text-[0.78rem] text-primary">◆ {flash}</p>}
          {!isOwner && (
            <p className="ascii-frame px-4 py-3 font-mono text-[0.78rem] text-fg-muted">
              ▒ viewing in read-only mode.
            </p>
          )}

          <article className="ascii-frame p-6">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-4">
              the submission
            </p>

            {ownDraft ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void save();
                }}
                className="space-y-5"
              >
                <label className="block">
                  <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
                    title
                  </span>
                  <input
                    type="text"
                    readOnly={!canEdit || locked}
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder={project?.title ?? 'a name for this version'}
                    className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-2 outline-none focus:border-primary focus:shadow-[0_0_0_3px_var(--primary-glow)] transition-shadow"
                  />
                </label>

                <label className="block">
                  <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
                    description
                  </span>
                  <textarea
                    rows={5}
                    readOnly={!canEdit || locked}
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="what's in this version, what changed, what to look at first"
                    className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-2 text-[0.92rem] outline-none focus:border-primary focus:shadow-[0_0_0_3px_var(--primary-glow)] transition-shadow resize-y"
                  />
                </label>

                <label className="block">
                  <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
                    result
                  </span>
                  <input
                    type="text"
                    readOnly={!canEdit || locked}
                    value={result}
                    onChange={(e) => setResult(e.target.value)}
                    placeholder="https://… (repo, demo, paper) or short reference"
                    className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-2 outline-none focus:border-primary focus:shadow-[0_0_0_3px_var(--primary-glow)] transition-shadow"
                  />
                  <p className="font-mono text-[0.7rem] text-fg-dim mt-1">
                    ▒ a URL or short reference. shown to the judges and on the public verdict.
                  </p>
                </label>

                {dirty && (
                  <p className="font-mono text-[0.78rem] text-warm">
                    Unsaved changes. {canEdit ? 'Sealing will include them.' : 'Copy your text before leaving this page.'}
                  </p>
                )}
                <div className="flex items-center gap-3 pt-2">
                  <button type="submit" disabled={!canEdit || locked || !dirty} className="btn">
                    {busy ? 'saving…' : 'save changes'}
                  </button>
                </div>
              </form>
            ) : (
              <dl className="space-y-4">
                <div>
                  <dt className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-1">
                    title
                  </dt>
                  <dd className="font-display italic text-2xl text-fg">
                    {sub.title || project?.title || '(no title)'}
                  </dd>
                </div>
                {sub.description && (
                  <div>
                    <dt className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-1">
                      description
                    </dt>
                    <dd className="text-fg-muted text-[0.95rem] whitespace-pre-wrap">
                      {sub.description}
                    </dd>
                  </div>
                )}
                {sub.result && (
                  <div>
                    <dt className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-1">
                      result
                    </dt>
                    <dd className="font-mono text-[0.92rem] text-fg break-all">
                      {sub.result}
                    </dd>
                  </div>
                )}
              </dl>
            )}
          </article>

          {/* plates & evidence */}
          {(files.length > 0 || canEdit || plateError) && (
            <article className="ascii-frame p-6">
              <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-4">
                plates &amp; evidence · {files.length}
              </p>

              {files.length === 0 && !plateError ? (
                <p className="ritual text-fg-muted text-[0.95rem] mb-4">
                  No attachments yet.
                </p>
              ) : (
                <ul className="grid gap-3 sm:grid-cols-2 mb-4">
                  {files.map((f) => {
                    const isImage = f.mime_type.startsWith('image/');
                    const canSeeBlob = isOwner || me?.role === 'admin';
                    const blobUrl = `/api/submissions/${sub.id}/files/${f.id}`;
                    return (
                      <li key={f.id} className="border border-rule overflow-hidden">
                        {isImage && canSeeBlob && (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img
                            src={blobUrl}
                            alt={f.filename}
                            className="w-full aspect-[3/2] object-cover"
                          />
                        )}
                        <div className="p-3 flex items-baseline justify-between gap-2">
                          <div className="min-w-0">
                            {canSeeBlob ? (
                              <a
                                href={blobUrl}
                                className="font-mono text-[0.78rem] text-fg hover:text-primary truncate block"
                              >
                                {f.filename}
                              </a>
                            ) : (
                              <p className="font-mono text-[0.78rem] text-fg truncate">
                                {f.filename}
                              </p>
                            )}
                            <p className="font-mono text-[0.66rem] uppercase tracking-wider text-fg-dim">
                              {f.is_public ? 'public image' : 'private'} · {f.mime_type} · {(f.size_bytes / 1024).toFixed(1)} kb
                            </p>
                          </div>
                          {canEdit && (
                            <button
                              type="button"
                              disabled={locked}
                              aria-label={`Remove ${f.filename}`}
                              onClick={() => void removePlate(f)}
                              className="font-mono text-[0.72rem] text-danger hover:underline shrink-0"
                            >
                              ✕
                            </button>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              {canEdit && (
                <div className="pt-4 border-t border-rule space-y-3">
                  <p className="font-mono text-[0.78rem] text-fg">Private evidence</p>
                  <p className="text-sm text-fg-muted" id="evidence-info">
                    Only the submitting team or individual and keepers can download the original.
                    Attach text, Markdown, CSV, JSON, a PDF, a ZIP or an image up to 10 MB.
                  </p>
                  <input
                    type="file"
                    aria-label="Attach private evidence"
                    aria-describedby="evidence-info"
                    accept=".txt,.md,.csv,.json,.pdf,.zip,.png,.jpg,.jpeg,.webp,.gif"
                    disabled={locked}
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (file) void uploadAttachment(file, 'private');
                      e.target.value = '';
                    }}
                    className="block w-full font-mono text-[0.78rem] text-fg-muted file:btn file:btn-ghost file:mr-4 file:font-mono file:text-[0.72rem] file:uppercase file:tracking-widest"
                  />
                  <p className="border-t border-rule pt-4 font-mono text-[0.78rem] text-fg">Public image</p>
                  <p className="text-sm text-fg-muted" id="plate-info">
                    Anyone with the link can see the processed image immediately, even on a draft.
                    Choose a PNG, JPEG, WebP or GIF up to 6 MB.
                  </p>
                  <div className="flex flex-wrap items-center gap-2 font-mono text-[0.72rem] uppercase tracking-widest">
                    <span className="text-fg-dim">effect</span>
                    {(['dither', 'halftone', 'none'] as ImageEffect[]).map((fx) => (
                      <button
                        key={fx}
                        type="button"
                        onClick={() => setEffect(fx)}
                        className={`border px-2.5 py-1 transition-colors ${
                          effect === fx
                            ? 'border-primary text-primary'
                            : 'border-rule text-fg-muted hover:text-fg'
                        }`}
                      >
                        {fx}
                      </button>
                    ))}
                  </div>
                  <input
                    type="file"
                    aria-label="Attach a public image"
                    aria-describedby="plate-info"
                    accept="image/png,image/jpeg,image/webp,image/gif"
                    disabled={locked}
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) void uploadAttachment(f, 'public');
                      e.target.value = '';
                    }}
                    className="block w-full font-mono text-[0.78rem] text-fg-muted file:btn file:btn-ghost file:mr-4 file:font-mono file:text-[0.72rem] file:uppercase file:tracking-widest"
                  />
                  {uploading && (
                    <p role="status" className="font-mono text-[0.72rem] text-warm">Updating attachments…</p>
                  )}
                </div>
              )}

              {plateError && (
                <p role="alert" className="ascii-frame !border-danger px-3 py-2 mt-3 font-mono text-[0.78rem] text-danger">
                  ✕ {plateError}{' '}
                  <button type="button" disabled={locked} className="underline" onClick={() => void loadFiles(sub.id)}>
                    Refresh files
                  </button>
                </p>
              )}
            </article>
          )}

          {/* scores when final */}
          {scores.length > 0 && (
            <article className="ascii-frame !border-accent p-6">
              <p className="font-mono text-[0.7rem] uppercase tracking-widest text-accent mb-4">
                ✺ the verdict
              </p>
              {scores.map((s) => (
                <div key={s.id} className="space-y-3">
                  <p className="font-display italic text-4xl text-accent tabular-nums leading-none">
                    {s.score_value.toFixed(1)}
                  </p>
                  {Object.keys(s.breakdown).length > 0 && (
                    <ul className="grid sm:grid-cols-2 gap-3 mt-3">
                      {Object.entries(s.breakdown).map(([k, v]) => (
                        <li key={k}>
                          <div className="flex items-baseline justify-between mb-1">
                            <span className="font-mono text-[0.66rem] uppercase tracking-widest text-fg-dim">
                              {k}
                            </span>
                            <span className="font-mono text-[0.85rem] text-accent tabular-nums">
                              {v.toFixed(1)}
                            </span>
                          </div>
                          <div className="h-1 bg-rule overflow-hidden">
                            <div className="h-full bg-accent" style={{ width: `${v}%` }} />
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                  {s.notes && (
                    <p className="ritual text-fg-muted text-[0.95rem] border-l-2 border-accent pl-3 mt-3">
                      {s.notes}
                    </p>
                  )}
                  <p className="font-mono text-[0.66rem] uppercase tracking-widest text-fg-dim mt-3">
                    scored by {s.scorer_version}
                  </p>
                </div>
              ))}
            </article>
          )}
        </div>

        {/* SIDEBAR — meta + state machine */}
        <aside className="space-y-6">
          <div className="ascii-frame p-5">
            <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
              meta
            </p>
            <ul className="font-mono text-[0.78rem] space-y-2">
              <li>
                <span className="text-fg-dim">version  </span>
                <span className="text-fg tabular-nums">v{sub.version}</span>
              </li>
              <li>
                <span className="text-fg-dim">status   </span>
                <span className={STATUS_TONE[sub.status]}>
                  {STATUS_GLYPH[sub.status]} {sub.status}
                </span>
              </li>
              <li>
                <span className="text-fg-dim">project  </span>
                {project ? (
                  <Link
                    href={`/project/?id=${sub.project_id}`}
                    className="text-fg hover:text-primary"
                  >
                    {project.title}
                  </Link>
                ) : (
                  <span className="text-fg break-all">{sub.project_id.slice(0, 8)}…</span>
                )}
              </li>
              <li>
                <span className="text-fg-dim">team     </span>
                <Link
                  href={`/participant/?id=${sub.participant_id}`}
                  className="text-fg hover:text-primary"
                >
                  {participant?.display_name ?? sub.participant_id.slice(0, 8)}
                </Link>
              </li>
              <li>
                <span className="text-fg-dim">modified </span>
                <span className="text-fg-muted tabular-nums">
                  {displayInstant(sub.modified_at)}
                </span>
              </li>
            </ul>
          </div>

          {/* state machine */}
          {isOwner && can('submit') && (
            <div className="ascii-frame p-5">
              <p className="font-mono text-[0.7rem] uppercase tracking-widest text-fg-dim mb-3">
                state machine
              </p>
              <p className="ritual text-fg-muted text-[0.95rem] mb-4">
                {sub.status === 'draft' &&
                  'Seal the current draft when ready. Only sealed versions enter the standings.'}
                {sub.status === 'final' &&
                  'Sealed. Withdraw it if you want to pull it back out of the running.'}
                {sub.status === 'withdrawn' &&
                  'Withdrawn. The submission stays in the audit log but is not scored.'}
              </p>
              <div className="flex flex-col gap-2">
                {sub.status === 'draft' && (
                  <button
                    type="button"
                    disabled={locked}
                    onClick={() => save('final')}
                    className="btn justify-center"
                  >
                    ◆ seal as final
                  </button>
                )}
                {sub.status === 'final' && (
                  <button
                    type="button"
                    disabled={locked}
                    onClick={() => save('withdrawn')}
                    className="btn btn-ghost justify-center !border-danger !text-danger"
                  >
                    ✕ withdraw
                  </button>
                )}
                {sub.status === 'withdrawn' && (
                  <p className="font-mono text-[0.72rem] text-fg-dim">
                    <Link href="/submissions/new/" className="underline">start a new draft</Link>
                  </p>
                )}
              </div>
            </div>
          )}
        </aside>
      </section>
    </>
  );
}
