'use client';

import { PageHeader } from '../../components/page-header';

export default function PrivacyPage() {
  return (
    <>
      <PageHeader
        prompt="ritual.privacy()"
        title="Privacy"
        subtitle="What we keep, what others can see, and what you can change."
      />

      <section className="mx-auto w-full max-w-2xl px-6 py-10 ritual text-fg-muted text-[1.02rem] leading-relaxed space-y-8">
        <div>
          <h2 className="font-display italic text-[1.5rem] text-fg mb-2">
            Your session
          </h2>
          <p>
            Signing in sets an HTTP-only session cookie. It expires automatically.
            You can sign out at any time. Your browser also remembers your theme
            and, in a demo, your chosen stage. The site uses aggregate statistics
            without third-party advertising trackers.
          </p>
        </div>

        <div>
          <h2 className="font-display italic text-[1.5rem] text-fg mb-2">
            What we collect
          </h2>
          <ul className="list-none space-y-2">
            <li>
              <span className="text-primary mr-2" aria-hidden>
                ◆
              </span>
              Your email address, application answers and preferences help the
              organizers review your application and contact you.
            </li>
            <li>
              <span className="text-primary mr-2" aria-hidden>
                ◆
              </span>
              Your profile, team memberships, projects, entries, attachments and
              scores. Events with awards also record jury assignments and votes.
            </li>
            <li>
              <span className="text-primary mr-2" aria-hidden>
                ◆
              </span>
              An audit trail of consequential admin actions, for accountability.
            </li>
          </ul>
        </div>

        <div>
          <h2 className="font-display italic text-[1.5rem] text-fg mb-2">
            What others can see
          </h2>
          <p>
            Your public name and affiliation are optional. Your portrait has a
            separate setting. You can change either choice in{' '}
            <a href="/profile/" className="text-primary underline">your profile</a>.
            Without permission, the public roster uses an alias for you.
          </p>
          <p className="mt-3">
            Team names, project proposals, eligible final entries and results can
            appear publicly. Anyone with a public image link can open it, even
            before hand-in. Private evidence is for the submitting individual or
            team and the keepers. Leave personal details out of public text.
          </p>
        </div>

        <div>
          <h2 className="font-display italic text-[1.5rem] text-fg mb-2">
            Archives and corrections
          </h2>
          <p>
            The public archive excludes account email addresses, application
            answers, draft entries and private evidence. Organizers can keep
            separate recovery copies containing the full database and files.
            Changes to the live event cannot recall copies already downloaded.
            Contact the organizer to request access, correction or deletion.
          </p>
        </div>

        <p className="font-mono text-[0.72rem] uppercase tracking-widest text-fg-dim pt-4 border-t border-rule">
          ▒ the ritual keeps only what the work requires
        </p>
      </section>
    </>
  );
}
