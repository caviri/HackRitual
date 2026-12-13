import { expect, test, type Page } from '@playwright/test';

// Run against the static export. Intercept every API call so even a dropped
// receipt or a time jump is deterministic and never touches a real event.
const solo = { id: 'solo', display_name: 'Mira Vale', type: 'human', status: 'active' };
const team = { id: 'team', display_name: 'Owls', type: 'team', status: 'active', members: [] };
const project = {
  id: 'project', title: 'First idea', status: 'approved',
  proposed_by_participant_id: team.id, created_at: '2030-06-01T10:00:00Z',
};
const draft = {
  id: 'work', participant_id: team.id, project_id: project.id, status: 'draft',
  version: 2, title: 'Test build', modified_at: '2030-06-01T10:00:00Z',
};
const event = {
  id: 'live', state: 'OPEN', title: 'The live gathering', auto_transitions: true,
  start: '2030-06-01T13:00:00+02:00', end: '2030-06-01T12:00:00Z',
  config: { registration_open: true },
};

test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(new Date('2030-06-01T11:45:00Z'));
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url());
    const responses: Record<string, unknown> = {
      '/api/health': { db_ok: true, event_id: event.id, demo_stages: false },
      '/api/auth/me': { role: 'admin', participant: solo, participants: [solo, team] },
      '/api/event': event,
      '/api/admin/dashboard': { event, metrics: {} },
      '/api/admin/roster': { entries: [], totals: { confirmed: 1, waiting: 0, teams: 1, agents: 0 } },
      '/api/admin/audit': { entries: [] },
      '/api/leaderboard': { entries: [], event_state: 'OPEN' },
      '/api/projects': [project],
      '/api/projects/project': project,
      '/api/participants': { participants: [solo, team], total: 2, page: 1, pages: 1 },
      '/api/submissions': [draft],
      '/api/submissions/work': draft,
      '/api/log': { entries: [] },
    };
    return route.fulfill({ json: responses[url.pathname] ?? [] });
  });
});

const cases = [
  {
    path: '/apply/', endpoint: '/api/applications', receipt: { id: 'petition', status: 'pending' },
    fields: [['name', 'Mira Vale'], ['email', 'mira@example.org']], action: /file the petition/i,
  },
  {
    path: '/teams/new/', endpoint: '/api/teams', receipt: { ...team, invite_code: 'feathers' },
    fields: [['team name', team.display_name]], action: /summon the team/i,
  },
  {
    path: '/projects/new/', endpoint: '/api/projects', receipt: { ...project, status: 'proposed' },
    fields: [['title', project.title], ['description', 'A new idea']], action: /propose/i,
  },
  {
    path: '/submissions/new/', endpoint: '/api/submissions', receipt: draft,
    fields: [['title', draft.title]], action: /save draft/i,
  },
];

for (const c of cases) {
  test(`${c.path} · a retry recovers a lost receipt for the same write`, async ({ page }) => {
    const requests: { key: string; body: unknown }[] = [];
    await page.route(`**${c.endpoint}`, (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      requests.push({
        key: route.request().headers()['idempotency-key'],
        body: route.request().postDataJSON(),
      });
      if (requests.length === 1) return route.abort('connectionreset');
      if (requests.length === 2) return route.fulfill({ status: 201, json: {} });
      return route.fulfill({ status: 201, json: c.receipt });
    });
    await page.goto(c.path);
    const form = page.locator('main form');
    if (c.path.includes('/new/') && !c.path.startsWith('/teams')) {
      await form.getByRole('radio', { name: /Owls/ }).check();
    }
    for (const [name, value] of c.fields) await form.getByLabel(new RegExp(name, 'i')).fill(value);
    await form.getByRole('button', { name: c.action }).click();
    for (let i = 0; i < 2; ++i) {
      await expect(form.getByRole('alert')).toContainText(/retry/i);
      for (const [name, value] of c.fields) await expect(form.getByLabel(new RegExp(name, 'i'))).toHaveValue(value);
      await form.getByRole('button', { name: /retry/i }).click();
    }
    await expect(page.locator('main')).toContainText(`receipt · ${c.receipt.id}`);
    expect(requests[0].key).toBeTruthy();
    expect(requests).toEqual([requests[0], requests[0], requests[0]]);
    if (c.path.startsWith('/projects') || c.path.startsWith('/submissions')) {
      await expect(page.locator('main')).toContainText(team.display_name);
      expect(requests[0].body).toHaveProperty(
        c.path.startsWith('/projects') ? 'proposed_by_participant_id' : 'participant_id', team.id,
      );
    }
  });
}

async function fillPetition(page: Page) {
  await page.goto('/apply/');
  await page.getByLabel('name', { exact: true }).fill('Mira Vale');
  await page.getByLabel('email', { exact: true }).fill('mira@example.org');
  await page.getByRole('button', { name: /file the petition/i }).click();
}

test('a closed petition desk has a distinct refusal from an existing address', async ({ page }) => {
  const keys: string[] = [];
  await page.route('**/api/applications', (route) => {
    keys.push(route.request().headers()['idempotency-key']);
    const detail = keys.length === 1 ? 'An application with this email already exists.' : 'Registration is closed.';
    return route.fulfill({ status: 409, json: { detail } });
  });
  await fillPetition(page);
  await expect(page.locator('main').getByRole('alert')).toContainText(/already exists/i);
  await page.getByLabel('email', { exact: true }).fill('other@example.org');
  await page.locator('main form button[type=submit]').click();
  await expect(page.locator('main').getByRole('alert')).toContainText(/registration is closed/i);
  expect(keys[0]).not.toEqual(keys[1]);
});

test('registration closure leaves the sign-in path open', async ({ page }) => {
  await page.route('**/api/event', (route) => route.fulfill({
    json: { ...event, config: { registration_open: false } },
  }));
  await page.goto('/apply/');
  await expect(page.locator('main')).toContainText(/registration is closed/i);
  await expect(page.locator('main button[type=submit]')).toBeDisabled();
  await expect(page.locator('main a[href="/signin/"]')).toBeVisible();
});

test('a rate limit while recovering a lost receipt cannot rotate the key', async ({ page }) => {
  const keys: string[] = [];
  await page.route('**/api/applications', (route) => {
    keys.push(route.request().headers()['idempotency-key']);
    if (keys.length === 1) return route.abort('connectionreset');
    if (keys.length === 2) return route.fulfill({ status: 429, json: { detail: 'Too many requests' } });
    return route.fulfill({ status: 201, json: { id: 'petition', status: 'pending' } });
  });
  await fillPetition(page);
  await page.getByRole('button', { name: /retry petition/i }).click();
  await expect(page.locator('main').getByRole('alert')).toContainText('Too many requests');
  await page.locator('main form button[type=submit]').click();
  await expect(page.locator('main')).toContainText('receipt · petition');
  expect(new Set(keys).size).toBe(1);
});

test('a real event ignores demo overrides and the countdown survives reload', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('hackritual:demo_stage', 'ARCHIVED'));
  const headers: (string | undefined)[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/')) headers.push(r.headers()['x-demo-stage']);
  });
  await page.goto('/?stage=FINAL');
  await expect(page.getByRole('heading', { level: 1 })).toContainText(event.title);
  await expect(page.getByRole('timer')).toContainText('00:15:00');
  await page.clock.setFixedTime(new Date('2030-06-01T11:57:00Z'));
  await page.reload();
  await expect(page.getByRole('timer')).toContainText('00:03:00');
  expect(headers.filter(Boolean)).toEqual([]);
});

test('a manual event stays open until the keeper freezes it, even after the scheduled end', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2030-06-01T12:30:00Z'));
  let state = 'OPEN';
  await page.route('**/api/event', (route) => route.fulfill({ json: { ...event, state, auto_transitions: false } }));
  await page.goto('/submissions/new/');
  await page.getByRole('radio', { name: /Owls/ }).check();
  await page.getByPlaceholder('first working slice').fill('Keep this');
  const save = page.getByRole('button', { name: /save draft/i });
  await expect(save).toBeEnabled();
  state = 'FROZEN';
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(save).toBeDisabled();
  await expect(page.getByPlaceholder('first working slice')).toHaveValue('Keep this');
});

test('refused hand-in keeps the current text and evidence visible without claiming success', async ({ page }) => {
  const evidence = { id: 'file', filename: 'audit.txt', mime_type: 'text/plain', size_bytes: 10 };
  let state = 'OPEN';
  await page.route('**/api/event', (route) => route.fulfill({ json: { ...event, state } }));
  await page.route('**/api/submissions/work/files', (route) => route.fulfill({ json: [evidence] }));
  await page.route('**/api/submissions/work', (route) => {
    if (route.request().method() !== 'PATCH') return route.fallback();
    state = 'FROZEN';
    return route.fulfill({ status: 409, json: { detail: 'Submissions are closed.' } });
  });
  await page.goto('/submission/?id=work');
  const changes = page.locator('main form').getByLabel('description');
  await changes.fill('Never discard this text');
  await expect(page.getByRole('button', { name: 'Remove audit.txt' })).toBeVisible();
  page.once('dialog', (dialog) => dialog.accept());
  await page.getByRole('button', { name: /seal as final/i }).click();
  await expect(page.locator('main').getByRole('alert')).toContainText('Submissions are closed.');
  await expect(changes).toHaveValue('Never discard this text');
  await expect(changes).not.toBeEditable();
  await expect(page.getByRole('link', { name: 'audit.txt' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Remove audit.txt' })).toHaveCount(0);
  await expect(page.locator('main')).not.toContainText('Version 2 is final.');
});

test('the overview shows personal and team drafts and excludes another participant’s work', async ({ page }) => {
  await page.route('**/api/submissions/mine', (route) => route.fulfill({ json: [
    draft,
    { ...draft, title: 'Solo notes', id: 'mine', participant_id: solo.id },
    { ...draft, title: 'Unrelated notes', id: 'other', participant_id: 'stranger' },
  ] }));
  await page.goto('/overview/');
  await expect(page.getByRole('link', { name: draft.title })).toHaveAttribute('href', '/submission/?id=work');
  await expect(page.getByRole('link', { name: 'Solo notes' })).toHaveAttribute('href', '/submission/?id=mine');
  await expect(page.locator('main')).not.toContainText('Unrelated notes');
});

test('only an advertised demo snapshot receives its requested stage', async ({ page }) => {
  await page.route('**/api/health', (route) => route.fulfill({ json: { db_ok: true, demo_stages: true } }));
  const check = page.waitForRequest((r) => r.url().endsWith('/api/event'));
  await page.goto('/?stage=OPEN');
  expect((await check).headers()['x-demo-stage']).toBe('OPEN');
  await expect(page.getByText('demo stages', { exact: false })).toBeVisible();
});

test('a failed health check cannot enable a demo or fabricate a receipt', async ({ page }) => {
  await page.route('**/api/health', (route) => route.abort());
  await page.route('**/api/applications', (route) => route.fulfill({ status: 405 }));
  await fillPetition(page);
  await expect(page.locator('main').getByRole('alert')).toContainText(/retry/i);
  await expect(page.getByText(/demo · stage/)).toHaveCount(0);
});

test('a missing login response cannot admit a visitor', async ({ page }) => {
  await page.route('**/api/auth/login', (route) => route.abort());
  await page.goto('/signin/');
  await page.getByLabel('access key', { exact: true }).fill('temporary-key');
  await page.getByRole('button', { name: /step through the gate/i }).click();
  await expect(page.locator('main').getByRole('alert')).toContainText(/retry/i);
  await expect(page.getByText('You are in the circle.')).toHaveCount(0);
});

test('the named project comes from the score, even when another project has the same proposer', async ({ page }) => {
  const winner = { ...project, id: 'winner', title: 'The scored idea' };
  await page.route('**/api/event', (route) => route.fulfill({ json: { ...event, state: 'FINAL' } }));
  await page.route('**/api/leaderboard?*', (route) => route.fulfill({ json: {
    event_state: 'FINAL', entries: [{ rank: 1, project: winner, participant: team, score: 30 }],
  } }));
  await page.goto('/');
  const card = page.getByRole('article').filter({ hasText: 'first' });
  await expect(card.getByRole('link', { name: winner.title })).toHaveAttribute('href', '/project/?id=winner');
  await expect(page.getByRole('timer')).toHaveCount(0);
});

test('refreshing a published event clears stale scores, projects and people after failed reads', async ({ page }) => {
  let unavailable = false;
  await page.route('**/api/event', (route) => route.fulfill({ json: { ...event, state: 'FINAL' } }));
  await page.route('**/api/leaderboard?*', (route) => unavailable ? route.abort() : route.fulfill({ json: {
    event_id: event.id, event_state: 'FINAL', entries: [{ rank: 1, project, participant: team, score: 30 }],
  } }));
  await page.route('**/api/participants?*', (route) => unavailable ? route.abort() : route.fallback());
  await page.route('**/api/projects', (route) => unavailable ? route.abort() : route.fallback());
  await page.goto('/');
  await expect(page.getByRole('article').filter({ hasText: 'first' })).toContainText(project.title);
  await expect(page.locator('main')).toContainText(solo.display_name);
  unavailable = true;
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.locator('main')).not.toContainText(project.title);
  await expect(page.locator('main')).not.toContainText(solo.display_name);
  await expect(page.locator('main').getByRole('link', { name: /^see all 0/ })).toHaveCount(2);
  await expect(page.locator('main').getByRole('article')).toHaveCount(0);
});

test('a waiting participant sees their status before attempting to propose or hand in', async ({ page }) => {
  const seat = { ...solo, is_waiting: true };
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { role: 'participant', participant: seat } }));
  await page.goto('/overview/');
  await expect(page.locator('main')).toContainText(/waitlist/i);
  await expect(page.locator('main').getByRole('link', { name: /start a draft|propose/i })).toHaveCount(0);
  await page.goto('/submissions/new/');
  await expect(page.locator('main')).toContainText(/waiting list/i);
  await expect(page.getByRole('button', { name: /save draft/i })).toBeDisabled();
});

test('a keeper without a participant seat can still reach the console from overview', async ({ page }) => {
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { role: 'admin', participant: null } }));
  await page.goto('/overview/');
  await expect(page.locator('main').getByRole('link', { name: /admin console/i })).toHaveAttribute('href', '/admin/');
  await expect(page.locator('main').getByRole('link', { name: /sign in/i })).toHaveCount(0);
});

test('drafting identifies both proposed and approved projects and excludes rejected ones', async ({ page }) => {
  await page.route('**/api/projects', (route) => route.fulfill({ json: [
    project, { ...project, id: 'idea', title: 'New idea', status: 'proposed' },
    { ...project, id: 'removed', title: 'Old idea', status: 'rejected' },
  ] }));
  await page.goto('/submissions/new/');
  await expect(page.getByRole('button', { name: /First idea.*approved/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /New idea.*proposed/i })).toBeVisible();
  await expect(page.locator('main')).not.toContainText('Old idea');
});

test('a draft left open over the deadline preserves the text without accepting any more changes', async ({ page }) => {
  await page.goto('/submission/?id=work');
  const form = page.locator('main form');
  const changes = form.getByLabel('description');
  await changes.fill('local revision');
  await expect(page.getByRole('button', { name: /seal as final/ })).toBeEnabled();
  await page.clock.setFixedTime(new Date(event.end));
  await expect(changes).toHaveValue('local revision');
  await expect(changes).not.toBeEditable();
  await expect(page.getByRole('button', { name: /seal as final/ })).toHaveCount(0);
  await expect(page.locator('input[type=file]')).toHaveCount(0);
  await expect(form.getByRole('button', { name: /save changes/ })).toBeDisabled();
});

test('sealing a team draft hands in the current text, including edits made since save', async ({ page }) => {
  await page.route('**/api/submissions/work', (route) => {
    if (route.request().method() !== 'PATCH') return route.fallback();
    return route.fulfill({ json: { ...draft, ...route.request().postDataJSON() } });
  });
  await page.goto('/submission/?id=work');
  await page.locator('main form').getByLabel('description').fill('current revision');
  page.once('dialog', (dialog) => dialog.accept());
  const save = page.waitForRequest((request) => request.method() === 'PATCH');
  await page.getByRole('button', { name: /seal as final/ }).click();
  expect((await save).postDataJSON()).toMatchObject({ status: 'final', description: 'current revision' });
  await expect(page.locator('main')).toContainText('current revision');
  await expect(page.locator('input[type=file]')).toHaveCount(0);
});

test('team membership can be claimed by invite code', async ({ page }) => {
  await page.route('**/api/teams/join?*', (route) => route.fulfill({ json: team }));
  await page.goto('/teams/');
  await page.getByLabel(/invite code/i).fill('key + code');
  const request = page.waitForRequest((r) => r.method() === 'POST');
  await page.getByRole('button', { name: /join team/i }).click();
  expect(new URL((await request).url()).searchParams.get('invite_code')).toBe('key + code');
  await expect(page.getByRole('status')).toContainText(team.display_name);
});

test('record 101 is searchable in the roster', async ({ page }) => {
  await page.route('**/api/participants?*', (route) => {
    const number = Number(new URL(route.request().url()).searchParams.get('page') || 1);
    const participants = Array.from({ length: number === 1 ? 100 : 1 }, (_, n) => {
      const id = String((number - 1) * 100 + n + 1);
      return { ...solo, id, display_name: 'Member ' + id };
    });
    return route.fulfill({ json: { participants, page: number, total: 101, pages: 2 } });
  });
  await page.goto('/participants/');
  await page.getByRole('searchbox').fill('Member 101');
  await expect(page.locator('main a[href="/participant/?id=101"]')).toBeVisible();
  await expect(page.locator('main a[href="/participant/?id=1"]')).toHaveCount(0);
});

test('keeper roster links team membership and petition status to a missing final', async ({ page }) => {
  const member = { user_id: 'owner', application_id: 'petition', email: 'mira@example.org', display_name: 'Mira', role_in_team: 'captain', application_status: 'approved' };
  await page.route('**/api/admin/roster', (route) => route.fulfill({ json: {
    totals: { confirmed: 1, waiting: 0, teams: 2, agents: 0 },
    entries: [
      { ...solo, members: [member], draft_count: 0, final_count: 0 },
      { ...team, members: [member], draft_count: 1, final_count: 0 },
      { ...team, id: 'larch', display_name: 'Larch', draft_count: 0, final_count: 1 },
    ],
  } }));
  await page.goto('/admin/roster/');
  await page.getByLabel('Teams missing a final').check();
  await expect(page.locator('main')).not.toContainText('Larch');
  await page.getByRole('searchbox').fill(member.email);
  const row = page.getByRole('row').filter({ hasText: team.display_name });
  await expect(row).toContainText('approved');
  await expect(row.getByRole('link', { name: 'approved' })).toHaveAttribute('href', '/admin/applications/?id=petition');
  await expect(row).toContainText('captain');
  await expect(row).toContainText('1 draft');
  await expect(page.getByRole('row')).toHaveCount(2);
});

test('a copied stable page URL renders safe formatting after a rename', async ({ page }) => {
  const article = {
    id: 'room', slug: 'room', title: 'New room title', visible: true,
    content: '## Arrival\n\n- **North** stairs\n- `Hall B`\n\n[Map](/timeline/) [Bad](javascript:void)\n\n<img src="missing" alt="raw html">',
  };
  // The production server returns the same static shell for each visible slug.
  await page.route('**/pages/room/', async (route) => {
    const response = await route.fetch({ url: new URL('/pages/', route.request().url()).href });
    return route.fulfill({ response });
  });
  await page.route('**/api/pages/room', (route) => route.fulfill({ json: article }));
  await page.goto('/pages/room/');
  await expect(page.getByRole('heading', { name: article.title })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Arrival' })).toBeVisible();
  await expect(page.locator('main li strong')).toHaveText('North');
  await expect(page.locator('main li code')).toHaveText('Hall B');
  await expect(page.getByRole('link', { name: 'Map' })).toHaveAttribute('href', '/timeline/');
  await expect(page.getByRole('link', { name: 'Bad' })).toHaveCount(0);
  await expect(page.locator('main img')).toHaveCount(0);
  await expect(page.locator('main')).toContainText('<img');
  await page.route('**/api/pages/room', (route) => route.fulfill({ status: 404 }));
  await page.reload();
  await expect(page.getByRole('heading', { name: /unknown page/i })).toBeVisible();
  await expect(page.locator('main')).not.toContainText('Hall B');
});

test.describe('keeper controls', () => {
  test.use({ timezoneId: 'Europe/Zurich' });

  test('limits, phase assignments and a local deadline extension update independently', async ({ page }) => {
    const phase = {
      id: 'build', name: 'Build', starts_at: '2030-06-01T11:00:00Z', ends_at: '2030-06-01T11:40:00Z',
    };
    const config = { registration_open: false, event_capacity: 0, team_capacity: 0, action_phases: {} };
    let current = { ...event, config, actions: { register: false, submit: true }, action_windows: {} };
    let extension: unknown;
    await page.route('**/api/event', (route) => route.fulfill({ json: current }));
    await page.route('**/api/phases', (route) => route.fulfill({ json: [phase] }));
    await page.route('**/api/admin/event/config', (route) => {
      const changes = route.request().postDataJSON();
      current = {
        ...current, config: { ...current.config, ...changes }, actions: { register: false, submit: false },
        action_windows: { submit: { ...phase, phase_id: phase.id } },
      };
      return route.fulfill({ json: current });
    });
    await page.route('**/api/admin/event/extend', (route) => {
      const body = route.request().postDataJSON();
      extension = body;
      current = {
        ...current, actions: { register: false, submit: true },
        action_windows: { submit: { ...phase, phase_id: phase.id, extended_until: body.until } },
      };
      return route.fulfill({ json: current });
    });
    await page.goto('/admin/');
    await page.getByLabel('Event capacity').fill('30');
    await page.getByLabel('Team capacity').fill('4');
    await page.getByLabel('Submission phase').selectOption('build');
    await page.getByRole('button', { name: 'Save limits and windows' }).click();
    await expect.poll(() => current.config).toMatchObject({
      registration_open: false, event_capacity: 30, team_capacity: 4, action_phases: { submit: 'build' },
    });
    await page.getByLabel('Extend until').fill('2030-06-01T13:55');
    await page.getByLabel('Reason for extension').fill('Recover outage time');
    await page.getByRole('button', { name: 'Extend deadline' }).click();
    await expect.poll(() => extension).toEqual({
      action: 'submit', until: '2030-06-01T11:55:00.000Z', reason: 'Recover outage time',
    });
    await page.goto('/timeline/');
    await expect(page.locator('main')).toContainText(/extended until/i);
    await page.goto('/');
    await expect(page.getByRole('timer')).toContainText('00:10:00');
    await page.goto('/apply/');
    await expect(page.locator('main')).toContainText(/registration is closed/i);
    await page.goto('/submissions/new/');
    await page.getByRole('radio', { name: /Owls/ }).check();
    const save = page.getByRole('button', { name: /save draft/i });
    await expect(save).toBeEnabled();
    await page.clock.setFixedTime(new Date('2030-06-01T11:55:00Z'));
    await expect(save).toBeDisabled();
  });

  test('a keeper can drop or reinstate a person, move a teammate and transfer captaincy', async ({ page }) => {
    const member = {
      member_id: 'membership', user_id: 'mira', display_name: 'Mira', role_in_team: 'member', email: 'mira@example.org',
    };
    const captain = { ...member, member_id: 'leader', user_id: 'finn', display_name: 'Finn', role_in_team: 'captain' };
    const counts = { draft_count: 0, final_count: 0, is_waiting: false };
    let active = true;
    const requests: unknown[] = [];
    await page.route('**/api/admin/roster', (route) => route.fulfill({ json: {
      totals: { confirmed: Number(active), waiting: 0, teams: 2, agents: 0 },
      entries: [
        { ...solo, ...counts, status: active ? 'active' : 'disabled', members: [member] },
        { ...team, ...counts, members: [member, captain] },
        { ...team, ...counts, id: 'pine', display_name: 'Pine' },
      ],
    } }));
    await page.route(/\/api\/(admin\/roster\/(solo|move)|teams\/team\/captain)$/, (route) => {
      const body = route.request().postDataJSON();
      requests.push(body);
      if (body.action) {
        active = body.action === 'reinstate';
        return route.fulfill({ json: { status: active ? 'active' : 'disabled', is_waiting: false } });
      }
      if (body.team_id) return route.fulfill({ json: { team_id: body.team_id, member_id: body.member_id } });
      return route.fulfill({ json: { status: 'success' } });
    });
    await page.goto('/admin/roster/');
    const human = page.getByRole('row').filter({ hasText: solo.display_name });
    for (const action of ['drop', 'reinstate']) {
      await human.getByRole('button', { name: new RegExp(`^${action}$`, 'i') }).click();
      await page.getByLabel('Reason for change').fill('Attendance correction');
      await page.getByRole('button', { name: `Confirm ${action}` }).click();
    }
    const row = page.getByRole('row').filter({ hasText: team.display_name });
    await row.getByRole('button', { name: 'Move Mira' }).click();
    await page.getByLabel('Destination team').selectOption('pine');
    await page.getByLabel('Reason for change').fill('Team switch');
    await page.getByRole('button', { name: 'Confirm move' }).click();
    await row.getByRole('button', { name: 'Make Mira captain' }).click();
    await page.getByRole('button', { name: 'Confirm transfer' }).click();
    await expect.poll(() => requests).toEqual([
      { action: 'drop', reason: 'Attendance correction' },
      { action: 'reinstate', reason: 'Attendance correction' },
      { member_id: 'membership', team_id: 'pine', reason: 'Team switch' },
      { member_id: 'membership' },
    ]);
  });

  test('a transition supersedes stale dashboard state and reopening is explicit', async ({ page }) => {
    let state = 'OPEN';
    let dashboards = 0;
    const transitions: unknown[] = [];
    await page.route('**/api/event', (route) => route.fulfill({ json: { ...event, state } }));
    await page.route('**/api/admin/dashboard', (route) => {
      dashboards++;
      return route.fulfill({ json: { event, metrics: {} } });
    });
    await page.route('**/api/admin/event/state', (route) => {
      const body = route.request().postDataJSON();
      transitions.push(body);
      state = body.state;
      return route.fulfill({ json: { id: event.id, state } });
    });
    page.on('dialog', (dialog) => dialog.accept());
    await page.goto('/admin/');
    await page.getByRole('button', { name: /seal the forge/i }).click();
    await expect(page.locator('main')).toContainText('The ritual is in FROZEN');
    await page.getByRole('button', { name: /reopen the forge/i }).click();
    await expect(page.locator('main')).toContainText('The ritual is in OPEN');
    expect(transitions[1]).toMatchObject({ state: 'OPEN', confirm: true });
    await expect.poll(() => dashboards).toBeGreaterThanOrEqual(3);
  });

  test('registration and local time changes round-trip without moving an untouched instant', async ({ page }) => {
    let current = event;
    await page.route('**/api/event', (route) => route.fulfill({ json: current }));
    await page.route('**/api/admin/event/config', (route) => {
      current = { ...current, config: route.request().postDataJSON() };
      return route.fulfill({ json: current });
    });
    await page.route('**/api/admin/event/meta', (route) => {
      current = { ...current, ...route.request().postDataJSON() };
      return route.fulfill({ json: current });
    });
    await page.goto('/admin/');
    await expect(page.getByLabel('starts')).toHaveValue('2030-06-01T13:00');
    await expect(page.getByLabel('ends')).toHaveValue('2030-06-01T14:00');
    await page.getByLabel('ends').fill('2030-06-01T15:30');
    await page.getByRole('button', { name: /save event identity/ }).click();
    await expect.poll(() => current.end).toBe('2030-06-01T13:30:00.000Z');
    expect(new Date(current.start).toISOString()).toBe('2030-06-01T11:00:00.000Z');
    await page.getByRole('button', { name: /close registration/i }).click();
    await expect(page.getByRole('button', { name: /open registration/i })).toBeVisible();
    expect(current.config.registration_open).toBe(false);
  });
});
