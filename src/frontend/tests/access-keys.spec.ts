import { expect, test } from '@playwright/test';

const user = { id: 'keeper-1', display_name: 'Mira Vale', email: 'mira@example.org' };
const petition = {
  id: 'new', name: user.display_name, email: user.email, source: 'form',
  created_at: '2030-06-01T10:00:00Z',
};
const approved = { ...petition, status: 'approved', user_id: user.id, user };

test.beforeEach(async ({ page }) => {
  let pending = true;
  await page.route('**/api/**', async (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === '/api/admin/applications/new/approve') {
      pending = false;
      return route.fulfill({ json: {
        ...approved, user: { ...user, access_password: 'elm-star-1234', is_waiting: false },
      } });
    }
    const responses: Record<string, unknown> = {
      '/api/health': { db_ok: true, event_id: 'test', demo_stages: false },
      '/api/event': {
        id: 'test', state: 'OPEN', title: 'Key test',
        start: '2030-06-01T09:00:00Z', end: '2030-06-02T09:00:00Z',
        config: { registration_open: true },
      },
      '/api/auth/me': { role: 'admin', email: 'admin@example.org' },
      '/api/admin/applications': {
        applications: [pending ? { ...petition, status: 'pending', user: null } : approved],
        counts: { pending: Number(pending), approved: Number(!pending), rejected: 0 }, total: 1,
      },
      '/api/admin/users/keeper-1/regenerate-password': {
        ...user, access_password: 'elm-wren-2345', is_waiting: false,
      },
      '/api/admin/users/import-csv': {
        created: [{
          user_id: 'somebody', name: 'Jin', email: 'jin@example.org',
          team: null, application_id: 'imported', access_password: 'oak-fern-3456',
          is_waiting: true, team_note: 'On the waiting list. Assign a team after promotion.',
        }],
        errors: [], skipped: [],
      },
    };
    return route.fulfill({ json: responses[pathname] ?? [] });
  });
});

test('approval shows a message immediately and only reissue can show a key after refresh', async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
    value: { writeText: async (text: string) => { document.body.dataset.testCopy = text; } },
  }));
  await page.goto('/admin/applications/');
  const panel = page.getByRole('region', { name: /deliver access keys/i });
  await page.getByRole('button', { name: /approve$/i }).press('Enter');
  await expect(panel).toContainText('elm-star-1234');
  await expect(panel).toContainText('mira@example.org');
  const mailto = await panel.getByRole('link', { name: /mailto/i }).getAttribute('href');
  expect(decodeURIComponent(mailto!)).toContain('mailto:mira@example.org');
  expect(decodeURIComponent(mailto!)).toContain('elm-star-1234');
  await panel.getByRole('button', { name: /copy message/i }).click();
  await expect(page.locator('body')).toHaveAttribute('data-test-copy', /elm-star-1234/);
  await page.reload();
  await page.getByRole('button', { name: /approved/i }).click();
  await expect(page.locator('main')).not.toContainText('elm-star-1234');
  await expect(panel).toHaveCount(0);
  page.once('dialog', (dialog) => dialog.accept());
  await page.getByRole('button', { name: /reforge key/i }).click();
  await expect(panel).toContainText('elm-wren-2345');
  await panel.getByRole('button', { name: /hide key/i }).click();
  await expect(panel).toHaveCount(0);
  await expect(page.locator('a[href^="mailto:"]')).toHaveCount(0);
});

test('CSV delivery on mobile supports manual copy when the clipboard is unavailable', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', { value: undefined }));
  await page.goto('/admin/applications/');
  await page.locator('input[type=file]').setInputFiles({
    name: 'people.csv', mimeType: 'text/csv', buffer: Buffer.from('name,email\nJin,jin@example.org\n'),
  });
  const panel = page.getByRole('region', { name: /deliver access keys/i });
  await expect(panel).toContainText('oak-fern-3456');
  await expect(panel).toContainText('On the waiting list. Assign a team after promotion.');
  await panel.getByRole('button', { name: /copy message/i }).click();
  await expect(panel.getByRole('textbox')).toHaveValue(/oak-fern-3456/);
  await expect(panel.getByRole('textbox')).toHaveValue(/waiting list for Key test/);
  await expect(panel.getByRole('link', { name: /mailto/i })).toHaveAttribute('href', /oak-fern-3456/);
  await page.reload();
  await expect(page.getByRole('button', { name: /approve$/i })).toBeVisible();
  await expect(page.locator('main')).not.toContainText('oak-fern-3456');
});

test('the event preset sets the first theme, public copy and credential message', async ({ page }) => {
  const preset = {
    theme: 'paper-grimoire', welcome: 'Bring a sketch.', location: 'Print room',
    application_intro: 'Tell us what to print.', organizer_email: 'print@example.org',
    credential_subject: 'A place at {event}', credential_intro: 'Welcome to {event}.',
  };
  await page.route('**/api/event/preset', (route) => route.fulfill({ json: preset }));
  await page.route('**/api/participants?*', (route) => route.fulfill({
    json: { participants: [], total: 0, page: 1, pages: 1 },
  }));
  await page.goto('/');
  await expect(page.locator('main')).toContainText(preset.welcome);
  await expect(page.locator('main')).toContainText(preset.location);
  await expect(page.getByRole('link', { name: preset.organizer_email })).toHaveAttribute(
    'href', 'mailto:print@example.org',
  );
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'paper-grimoire');
  await page.getByRole('button', { name: /theme:.*paper-grimoire/i }).click();
  await page.getByRole('option', { name: /hacker-solarpunk/i }).getByRole('button').click();
  await page.goto('/apply/');
  await expect(page.locator('main')).toContainText(preset.application_intro);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'hacker-solarpunk');
  await page.goto('/admin/applications/');
  await expect(page.getByRole('link', { name: preset.organizer_email })).toBeVisible();
  await page.getByRole('button', { name: /approve$/i }).press('Enter');
  const href = await page.getByRole('link', { name: /mailto/i }).getAttribute('href');
  const params = new URL(href!).searchParams;
  expect(params.get('subject')).toBe('A place at Key test');
  expect(params.get('body')).toContain('Welcome to Key test.');
  expect(params.get('body')).toContain('elm-star-1234');
  expect(params.get('body')).toContain('/signin/');
});

test('credential messages reflect the current place when reissued after promotion', async ({ page }) => {
  await page.route('**/api/admin/applications/new/approve', (route) => route.fulfill({ json: {
    ...approved, user: { ...user, access_password: 'elm-star-1234', is_waiting: true },
  } }));
  await page.goto('/admin/applications/');
  const panel = page.getByRole('region', { name: /deliver access keys/i });
  const mailto = panel.getByRole('link', { name: /mailto/i });
  await page.getByRole('button', { name: /approve$/i }).press('Enter');
  await expect(panel).toContainText('On the waiting list.');
  expect(decodeURIComponent((await mailto.getAttribute('href'))!)).toContain('waiting list for Key test');
  await page.getByRole('button', { name: /approved/i }).click();
  page.once('dialog', (dialog) => dialog.accept());
  await page.getByRole('button', { name: /reforge key/i }).click();
  await expect(panel).toContainText('elm-wren-2345');
  await expect(panel).not.toContainText('On the waiting list.');
  const updated = decodeURIComponent((await mailto.getAttribute('href'))!);
  expect(updated).toContain('Key test has been approved');
  expect(updated).not.toContain('elm-star-1234');
});
