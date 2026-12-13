import { readFile } from 'node:fs/promises';
import { expect, test, type Locator, type Page } from '@playwright/test';

test.skip(!process.env.HACKRITUAL_TEST_EVENT, 'Run tools/tests/run_journeys.py against a disposable event.');

test.beforeEach(async ({ page, baseURL }) => {
  expect(new URL(baseURL!).hostname).toBe('127.0.0.1');
  const event = await page.request.get('/api/event');
  expect((await event.json()).id).toBe(process.env.HACKRITUAL_TEST_EVENT);
  const login = await page.request.post('/api/auth/login', { data: { password: process.env.ADMIN_PASSWORD } });
  expect(login.ok()).toBeTruthy();
});

async function save(page: Page, link: Locator) {
  const [file] = await Promise.all([page.waitForEvent('download'), link.click()]);
  const path = await file.path();
  expect(await file.failure()).toBeNull();
  return { name: file.suggestedFilename(), data: await readFile(path!) };
}

test('keepers can save the showcase and a portable public archive', async ({ page }, testInfo) => {
  await page.goto('/admin/');
  await page.getByRole('link', { name: /event exports/i }).click();
  await expect(page).toHaveURL(/#exports$/);
  const panel = page.getByRole('region', { name: 'Event exports' });
  const html = await save(page, panel.getByRole('link', { name: 'Save HTML' }));
  expect(html.name).toMatch(/showcase\.html$/);
  const offline = await page.context().newPage();
  const requests: string[] = [];
  await offline.route('**/*', route => {
    requests.push(route.request().url());
    return route.abort();
  });
  await offline.setContent(html.data.toString());
  const embedded = JSON.parse((await offline.locator('#hackritual-showcase').textContent())!);
  expect(embedded.event.id).toBe(process.env.HACKRITUAL_TEST_EVENT);
  await expect(offline.getByRole('heading', { level: 1 })).toHaveText(embedded.event.title);
  expect(requests).toEqual([]);
  await offline.close();
  const digest = await save(page, panel.getByRole('link', { name: 'Save JSON' }));
  expect(JSON.parse(digest.data.toString()).event.id).toBe(process.env.HACKRITUAL_TEST_EVENT);
  await expect(panel.getByRole('radio', { name: 'Public' })).toBeChecked();
  await expect(panel.getByLabel(/Include activity log/i)).not.toBeChecked();
  await panel.getByRole('button', { name: 'Preview public ZIP' }).press('Enter');
  await expect(panel.getByRole('status')).toContainText('Participants');
  await panel.getByRole('button', { name: 'Create public ZIP' }).click();
  const file = await save(page, panel.getByRole('link', { name: /Download public ZIP/i }));
  expect(file.name).toMatch(/public-.*\.zip$/);
  expect(file.data.subarray(0, 4).toString('hex')).toBe('504b0304');
  await panel.screenshot({ path: testInfo.outputPath('public-export.png') });
});

test('the private preview and receipt expire as soon as options change', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 375, height: 820 });
  await page.goto('/admin/#exports');
  const panel = page.getByRole('region', { name: 'Event exports' });
  await panel.getByLabel(/Include activity log/i).check();
  await panel.getByRole('radio', { name: 'Private' }).check();
  await expect(panel.getByLabel(/Include activity log/i)).not.toBeChecked();
  await expect(panel).toContainText(/contact.*draft/i);
  await panel.getByRole('button', { name: 'Preview private ZIP' }).click();
  await expect(panel.getByRole('button', { name: 'Create private ZIP' })).toBeVisible();
  await panel.getByLabel(/Include activity log/i).check();
  await expect(panel.getByRole('button', { name: 'Create private ZIP' })).toHaveCount(0);
  await panel.getByRole('button', { name: 'Preview private ZIP' }).click();
  await expect(panel.getByText('Log entries', { exact: true })).toBeVisible();
  await panel.getByRole('button', { name: 'Create private ZIP' }).click();
  const file = await save(page, panel.getByRole('link', { name: /Download private ZIP/i }));
  expect(file.name).toMatch(/private-.*\.zip$/);
  expect(await panel.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBeTruthy();
  await panel.screenshot({ path: testInfo.outputPath('private-export.png') });
  await panel.getByRole('radio', { name: 'Public' }).check();
  await expect(panel.getByRole('link', { name: /Download .* ZIP/i })).toHaveCount(0);
  await expect(panel.getByRole('button', { name: 'Preview public ZIP' })).toBeVisible();
});

test('a stage preview cannot start a download on the live event', async ({ page }) => {
  await page.route('**/api/health', async route => {
    const response = await route.fetch();
    await route.fulfill({ json: { ...await response.json(), demo_stages: true } });
  });
  await page.goto('/admin/?stage=FINAL#exports');
  const panel = page.getByRole('region', { name: 'Event exports' });
  await expect(panel).toContainText('Switch to the live event');
  await expect(panel.getByRole('link')).toHaveCount(0);
  await expect(panel.getByRole('button')).toHaveCount(0);
});

test('the private final record appears only once work has been sealed', async ({ page }) => {
  let state = 'OPEN';
  await page.route('**/api/event', async route => {
    const response = await route.fetch();
    await route.fulfill({ json: { ...await response.json(), state } });
  });
  await page.goto('/admin/#exports');
  const panel = page.getByRole('region', { name: 'Event exports' });
  const record = panel.getByRole('link', { name: 'Download private final record' });
  await expect(panel.getByRole('link', { name: 'Save HTML' })).toBeVisible();
  await expect(record).toHaveCount(0);
  for (state of ['FINAL', 'ARCHIVED']) {
    await page.reload();
    await expect(record).toHaveAttribute('href', '/api/export.zip');
  }
});

test('an unconfirmed or mismatched archive never becomes a download', async ({ page }) => {
  await page.goto('/admin/#exports');
  const panel = page.getByRole('region', { name: 'Event exports' });
  const preview = panel.getByRole('button', { name: 'Preview public ZIP' });
  const create = panel.getByRole('button', { name: 'Create public ZIP' });
  await page.route('**/api/admin/export/preview?*', route => route.abort(), { times: 1 });
  await preview.click();
  await expect(panel.getByRole('alert')).toBeVisible();
  await expect(create).toHaveCount(0);
  await preview.click();
  await page.route('**/api/admin/export', route => route.fulfill({ status: 507, json: {} }), { times: 1 });
  await create.click();
  await expect(panel.getByRole('alert')).toContainText(/storage|space/i);
  await page.route('**/api/admin/export', async route => {
    const response = await route.fetch();
    await route.fulfill({ json: { ...await response.json(), redaction_mode: 'private' } });
  }, { times: 1 });
  await create.click();
  await expect(panel.getByRole('alert')).toContainText(/confirm/i);
  await expect(panel.getByRole('link', { name: /Download .* ZIP/i })).toHaveCount(0);
  await create.click();
  await expect(panel.getByRole('link', { name: /Download public ZIP/i })).toBeVisible();
});
