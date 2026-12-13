'use client';

import { PageHeader } from '../../../components/page-header';
import { AgentsPanel } from '../../../components/agents-panel';

export default function AdminAgentsPage() {
  return (
    <>
      <PageHeader
        prompt="ritual.admin.agents()"
        title="Agents"
        subtitle="Issue agent keys, manage team membership and revoke access. Event rules still govern submissions."
      />
      <section className="mx-auto w-full max-w-5xl px-6 py-10">
        <AgentsPanel scope="admin" />
      </section>
    </>
  );
}
