import { expect, test } from '@playwright/test';

const questions = [
  { id: 'hours', type: 'number', label: 'Hours available', required: true, options: [] },
  { id: 'mentor', type: 'boolean', label: 'Would you mentor?', required: true, options: [] },
  { id: 'track', type: 'single_choice', label: 'Track', options: ['Arts', 'Tools'] },
  { id: 'days', type: 'multiple_choice', label: 'Days', options: ['Saturday', 'Sunday'] },
];
const application = {
  id: 'original', status: 'approved', source: 'form', name: 'Mira', email: 'mira@example.org',
  created_at: '2030-06-01T10:00:00Z', question_snapshot: questions,
  answers: { hours: 0, mentor: false, track: 'Tools', days: ['Sunday'] },
  skills: ['Design', 'Rust'], ranked_project_interests: ['Owls', 'Spruce'],
  publish_profile: false, publish_portrait: true,
};
const report = {
  applications: [application], counts: { approved: 1, pending: 0, rejected: 0 }, total: 1,
};

test.beforeEach(async ({ page }) => {
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    const responses: Record<string, unknown> = {
      '/api/health': { event_id: 'test', db_ok: true, demo_stages: false },
      '/api/event': {
        id: 'test', state: 'OPEN', title: 'Form test',
        start: '2030-06-01T09:00:00Z', end: '2030-06-02T09:00:00Z',
        config: { registration_open: true },
      },
      '/api/auth/me': { role: 'admin' },
      '/api/applications/questions': questions,
      '/api/admin/applications': report,
      '/api/admin/applications/export': report,
    };
    return route.fulfill({ json: responses[path] ?? [] });
  });
});

test('typed answers and optional preferences survive a lost receipt', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const submissions: unknown[] = [];
  await page.route('**/api/applications', (route) => {
    submissions.push(route.request().postDataJSON());
    if (submissions.length === 1) return route.abort();
    return route.fulfill({ status: 201, json: { id: 'receipt-1', status: 'pending' } });
  });
  await page.goto('/apply/');
  await page.getByLabel('name', { exact: true }).fill('Mira');
  await page.getByLabel('email', { exact: true }).fill('mira@example.org');
  await page.getByLabel(/Hours available/).fill('0');
  await page.getByLabel(/Would you mentor/).selectOption({ label: 'No' });
  await page.getByLabel(/Track/).selectOption('Tools');
  await page.getByLabel('Sunday').check();
  await page.getByText('Skills and project preferences', { exact: true }).click();
  await page.getByLabel(/Skills, separated/).fill('Design, Rust');
  await page.getByLabel(/Ranked project interests/).fill('Owls\nSpruce');
  await expect(page.getByLabel(/publish my profile/i)).not.toBeChecked();
  await expect(page.getByLabel(/publish my portrait/i)).not.toBeChecked();
  await page.getByLabel(/publish my portrait/i).check();
  await page.getByRole('button', { name: /file the petition/i }).click();
  await expect(page.locator('main form').getByRole('alert')).toContainText(/retry/i);
  await expect(page.getByLabel(/Hours available/)).toHaveValue('0');
  await page.getByRole('button', { name: /retry petition/i }).click();
  await expect(page.locator('main')).toContainText('receipt · receipt-1');
  expect(submissions[0]).toEqual(submissions[1]);
  expect(submissions[0]).toMatchObject({
    answers: application.answers, skills: application.skills,
    ranked_project_interests: application.ranked_project_interests,
    publish_profile: false, publish_portrait: true, presented_questions: questions,
  });
});

test('a keeper sees saved labels, edits the next form and downloads the original', async ({ page }) => {
  await page.route('**/api/admin/applications/questions', (route) => {
    return route.fulfill({ json: route.request().postDataJSON().questions });
  });
  await page.goto('/admin/applications/?id=original');
  const row = page.locator('main li').filter({ hasText: 'mira@example.org' });
  await expect(row).toContainText('Hours available');
  await expect(row).toContainText('Would you mentor?');
  await expect(row).toContainText('No');
  await page.getByText('Application questions', { exact: true }).click();
  await page.getByLabel('Question 1', { exact: true }).fill('New label');
  const request = page.waitForRequest((r) => r.method() === 'PUT');
  await page.getByRole('button', { name: /save questions/i }).click();
  expect((await request).postDataJSON().questions[0].label).toBe('New label');
  await expect(page.locator('main')).toContainText('Questions saved');
  await expect(row).toContainText('Hours available');
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: /export applications/i }).click();
  const result = await download;
  expect(result.suggestedFilename()).toBe('applications.json');
  let data = '';
  for await (const chunk of await result.createReadStream()) data += chunk.toString();
  expect(JSON.parse(data)).toEqual(report);
});

test('retrying a form refresh keeps only answers to unchanged questions', async ({ page }) => {
  const revised = [{ ...questions[0], label: 'Hours needed' }, questions[1]];
  let reads = 0;
  await page.route('**/api/applications/questions', (route) => {
    reads++;
    if (reads === 2) return route.abort();
    return route.fulfill({ json: reads === 1 ? questions : revised });
  });
  await page.route('**/api/applications', (route) => route.fulfill({
    status: 409, json: { detail: 'The questions changed. Refresh the questions.' },
  }));
  await page.goto('/apply/');
  await page.getByLabel('name', { exact: true }).fill('Mira');
  await page.getByLabel('email', { exact: true }).fill('mira@example.org');
  await page.getByLabel(/Hours available/).fill('3');
  await page.getByLabel(/Would you mentor/).selectOption({ label: 'No' });
  await page.getByRole('button', { name: /file the petition/i }).click();
  await page.getByRole('button', { name: 'Refresh questions' }).click();
  await page.getByRole('button', { name: 'Retry', exact: true }).click();
  await expect(page.getByLabel(/Hours needed/)).toHaveValue('');
  await expect(page.getByLabel(/Would you mentor/)).toHaveValue('false');
  await expect(page.locator('main form').getByRole('alert')).toHaveCount(0);
});
