'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { PageHeader } from '../../../components/page-header';
import { api, type TrackDTO } from '../../../lib/api';
import {
  ActionNotice, FormError, IdentityPicker, useCreate, useIdentity,
} from '../../../components/event-form';

export default function NewProjectPage() {
  const [tracks, setTracks] = useState<TrackDTO[]>([]);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [trackId, setTrackId] = useState('');
  const identity = useIdentity();
  const { participant } = identity;
  const { busy, disabled, error, receipt: created, retry, submit } = useCreate(
    'propose', api.createProject, participant && title.trim() && description.trim() ? {
      title: title.trim(),
      description: description.trim(),
      track_id: trackId || undefined,
      proposed_by_participant_id: participant.id,
    } : null,
  );

  useEffect(() => {
    void api.tracks().then(setTracks);
  }, []);

  if (created) {
    return (
      <>
        <PageHeader
          prompt="ritual.project.proposed()"
          title="It has been proposed."
          subtitle="The proposal is ready for keeper review. You can start a draft for it during the submission window."
        />
        <section className="mx-auto w-full max-w-2xl px-6 py-12">
          <div className="ascii-frame p-6 mb-6 font-mono text-[0.85rem]">
            <p className="text-primary mb-2">▸ proposed by {participant?.display_name}</p>
            <p className="text-fg-muted mb-2 break-all">receipt · {created.id}</p>
            <p className="text-fg-muted leading-relaxed">
              <span className="text-fg">{created.title}</span> is now visible to all
              participants under <Link href="/projects/" className="text-primary hover:underline">/projects/</Link>.
              Its status begins as <span className="text-warm">proposed</span> and moves to <span className="text-primary">approved</span> once an admin signs off.
            </p>
          </div>
          <div className="flex gap-3">
            <Link href="/projects/" className="btn">
              ▸ see all projects
            </Link>
            <a href="/projects/new/" className="btn btn-ghost">
              propose another
            </a>
          </div>
        </section>
      </>
    );
  }

  return (
    <>
      <PageHeader
        prompt="ritual.project.propose()"
        title="Propose a project."
        subtitle="What do you want to build? Speak it plainly. Others will gather around it."
        back="/projects/"
        backLabel="all projects"
      />

      <section className="mx-auto w-full max-w-2xl px-6 py-12">
        <form onSubmit={submit} className="space-y-6">
          <ActionNotice action="propose" />
          <fieldset disabled={busy} className="min-w-0 space-y-6">
            <IdentityPicker identity={identity} />
            <label className="block">
              <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
                title
              </span>
              <input
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="mycelium-mesh"
                className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-3 outline-none focus:border-primary focus:shadow-[0_0_0_3px_var(--primary-glow)] transition-shadow"
                autoFocus
              />
            </label>

            <label className="block">
              <span className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim">
                description
              </span>
              <textarea
                required
                rows={6}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="A peer-to-peer protocol that treats each node like a hyphal tip…"
                className="mt-2 w-full bg-bg-elev border border-rule text-fg font-mono px-3 py-3 outline-none focus:border-primary focus:shadow-[0_0_0_3px_var(--primary-glow)] transition-shadow resize-y"
              />
              <p className="font-mono text-[0.7rem] text-fg-dim mt-1">
                ▒ plain prose. mention what it does, what it might become, and how
                it relates to the track.
              </p>
            </label>

            <fieldset>
              <legend className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim mb-2">
                track
              </legend>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => setTrackId('')}
                  className={`border px-3 py-1.5 font-mono text-[0.78rem] transition-colors ${
                    !trackId ? 'border-primary text-primary' : 'border-rule text-fg-muted hover:text-fg'
                  }`}
                >
                  ◇ no track
                </button>
                {tracks.length === 0 ? (
                  <span className="font-mono text-[0.72rem] text-fg-dim self-center">
                    (no tracks defined yet — the project will be unsorted)
                  </span>
                ) : (
                  tracks.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setTrackId(t.id)}
                      className={`border px-3 py-1.5 font-mono text-[0.78rem] transition-colors ${
                        trackId === t.id
                          ? 'border-primary text-primary'
                          : 'border-rule text-fg-muted hover:text-fg'
                      }`}
                    >
                      ◆ {t.name}
                    </button>
                  ))
                )}
              </div>
            </fieldset>

          </fieldset>
          <FormError message={error} />

          <div className="flex items-center gap-3 pt-4 border-t border-rule">
            <button type="submit" className="btn" disabled={disabled}>
              {busy ? 'proposing…' : retry ? 'retry proposal →' : 'propose →'}
            </button>
            <Link
              href="/projects/"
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
