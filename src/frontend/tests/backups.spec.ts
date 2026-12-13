import { expect, test } from '@playwright/test';

const latest = {
  name: 'fresh.zip', download_url: '/api/admin/backups/fresh.zip/download',
  created_at: '2030-06-01T11:40:00Z', size_bytes: 25000,
};
const older = {
  ...latest, name: 'earlier.zip', download_url: '/api/admin/backups/earlier.zip/download',
  created_at: '2030-06-01T10:00:00Z',
};
const schedule = { scheduled: true, interval_minutes: 60, retention: 6 };
const event = {
  id: 'test', title: 'The event', state: 'OPEN', start: '2030-06-01T10:00:00Z',
  end: '2030-06-01T16:00:00Z', config: { registration_open: true },
};

test.beforeEach(async ({ page }) => {
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    const responses: Record<string, unknown> = {
      '/api/health': { db_ok: true, demo_stages: false },
      '/api/auth/me': { id: 'keeper', role: 'admin' },
      '/api/event': event,
      '/api/admin/dashboard': { event, metrics: {} },
      '/api/admin/audit': { entries: [] },
      '/api/admin/roster': { totals: {} },
    };
    return route.fulfill({ json: responses[path] ?? [] });
  });
});

test('the keeper can create a snapshot during OPEN and download both retained copies', async ({ page }) => {
  let created = false;
  await page.route('**/api/admin/backups', (route) => {
    if (route.request().method() === 'POST') {
      created = true;
      return route.fulfill({ status: 201, json: latest });
    }
    return route.fulfill({
      json: { ...schedule, age_seconds: created ? 0 : 7200, backups: created ? [latest, older] : [older] },
    });
  });
  await page.goto('/admin/');
  const panel = page.getByRole('region', { name: 'Recovery snapshots' });
  await expect(panel).toContainText('2 hours ago');
  await expect(panel).toContainText('Every 60 minutes');
  await expect(panel).toContainText('Keep the latest 6');
  await expect(panel).toContainText('Overdue');
  await panel.getByRole('button', { name: 'Create snapshot' }).click();
  await expect(panel.getByRole('status')).toContainText('Snapshot verified');
  await expect(panel.getByRole('link', { name: /Download latest/ })).toHaveAttribute('href', latest.download_url);
  await panel.getByText(/Earlier snapshots/).click();
  await expect(panel.locator('a[href="' + older.download_url + '"]')).toBeVisible();
  await page.reload();
  await expect(panel).toContainText('Less than a minute ago');
  await expect(panel.getByRole('status')).toHaveCount(0);
});

test('a storage refusal leaves previous backups available without false success', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route('**/api/admin/backups', (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 507, json: { detail: 'Insufficient space' } })
    : route.fulfill({ json: { ...schedule, scheduled: false, age_seconds: 180, backups: [older] } }),
  );
  await page.goto('/admin/');
  const panel = page.getByRole('region', { name: 'Recovery snapshots' });
  await expect(panel).toContainText('Manual only');
  await panel.getByRole('button', { name: 'Create snapshot' }).click();
  await expect(panel.getByRole('alert')).toContainText(/space/i);
  await expect(panel.getByRole('status')).toHaveCount(0);
  await expect(panel.getByRole('link', { name: /Download latest/ })).toHaveAttribute('href', older.download_url);
  expect(await panel.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBeTruthy();
});
