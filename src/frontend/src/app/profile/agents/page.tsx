'use client';

import { PageHeader } from '../../../components/page-header';
import { AgentsPanel } from '../../../components/agents-panel';

export default function ProfileAgentsPage() {
  return (
    <>
      <PageHeader
        prompt="ritual.me.agents()"
        title="Your agents"
        subtitle="Issue a key for an independent agent. It can submit solo or for a team that has enlisted it."
        back="/profile/"
        backLabel="your portrait"
      />
      <section className="mx-auto w-full max-w-4xl px-6 py-10">
        <AgentsPanel scope="self" />
      </section>
    </>
  );
}
