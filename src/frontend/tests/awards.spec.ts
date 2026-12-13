import { expect, test } from '@playwright/test';

const nomination = {
  submission_id: 's1', project_id: 'p1', title: 'Lantern network',
  participant: 'Field mice', version: 2,
};
const category = {
  id: 'craft', title: 'Resourceful design', criteria: 'Which design makes the most of a small kit?',
  electorate: 'jury', state: 'open', winners: [],
};

test.beforeEach(async ({ page }) => {
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    const defaults: Record<string, unknown> = {
      '/api/health': { db_ok: true, demo_stages: false },
      '/api/event': { title: 'A gathering', state: 'FROZEN', config: { registration_open: false } },
      '/api/auth/me': { id: 'judge', role: 'judge' },
      '/api/awards': { enabled: true, categories: [category] },
      '/api/participants': { participants: [], total: 0, page: 1, pages: 1 },
    };
    return route.fulfill({ json: defaults[path] ?? [] });
  });
});

test('disabled awards stay out of the project list', async ({ page }) => {
  await page.route('**/api/awards', (route) => route.fulfill({ json: { enabled: false, categories: [] } }));
  await page.goto('/projects/');
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await expect(page.locator('main a[href="/awards/"]')).toHaveCount(0);
  await page.goto('/awards/');
  await expect(page.locator('main')).toContainText(/no awards are open/i);
  await expect(page.getByRole('radio')).toHaveCount(0);
});

test('a judge recovers the receipt after a lost response using the keyboard on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 760 });
  let voted: string | null = null;
  let calls = 0;
  await page.route('**/api/awards/ballot', (route) =>
    route.fulfill({ json: [{ ...category, choices: [nomination], voted_for: voted }] }),
  );
  await page.route('**/api/awards/craft/votes', (route) => {
    ++calls;
    voted = route.request().postDataJSON().submission_id;
    return route.abort('connectionreset');
  });
  await page.goto('/projects/');
  await page.locator('main a[href="/awards/"]').click();
  await expect(page.getByRole('heading', { name: category.title })).toBeVisible();
  await expect(page.locator('main a[href="/submission/?id=s1"]')).toBeVisible();
  const choice = page.getByRole('radio', { name: /Lantern network/ });
  await choice.focus();
  await page.keyboard.press('Space');
  await expect(choice).toBeChecked();
  await page.getByRole('button', { name: 'Cast vote' }).press('Enter');
  await expect(page.locator('main')).toContainText('Vote recorded for Lantern network');
  const [receipt] = await Promise.all([
    page.waitForResponse('**/api/awards/ballot'),
    page.reload(),
  ]);
  expect((await receipt.json())[0].voted_for).toBe(nomination.submission_id);
  await expect(page.locator('main')).toContainText('Vote recorded for Lantern network');
  await expect(page.getByRole('button', { name: 'Cast vote' })).toHaveCount(0);
  expect(calls).toEqual(1);
  expect(await page.locator('main').evaluate((main) => main.scrollWidth <= main.clientWidth)).toBeTruthy();
});

test('a ballot refresh removes the previous account’s receipt', async ({ page }) => {
  let voted: string | null = nomination.submission_id;
  await page.route('**/api/awards/ballot', (route) =>
    route.fulfill({ json: [{ ...category, choices: [nomination], voted_for: voted }] }),
  );
  await page.goto('/awards/');
  await expect(page.locator('main')).toContainText('Vote recorded for Lantern network');
  // A shared device signs in to another eligible account in a separate tab.
  voted = null;
  await page.getByRole('button', { name: 'Refresh awards' }).click();
  await expect(page.getByRole('button', { name: 'Cast vote' })).toBeVisible();
  await expect(page.locator('main')).not.toContainText('Vote recorded');
});

test('a keeper assigns a jury, closes the tally and separately publishes the winner', async ({ page }) => {
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { id: 'keeper', role: 'admin' } }));
  let state = '';
  const actions: string[] = [];
  const award = () => ({
    ...category, state, judge_ids: ['judge'], nominee_count: 1, vote_count: state === 'draft' ? 0 : 1,
    winners: state === 'closed' || state === 'published' ? [nomination] : [],
  });
  await page.route('**/api/admin/awards', (route) => {
    if (route.request().method() === 'GET') {
      return route.fulfill({ json: { categories: state ? [award()] : [], judges: [{ id: 'judge', label: 'Ada' }] } });
    }
    expect(route.request().postDataJSON()).toEqual({
      title: category.title, criteria: category.criteria, electorate: 'jury', judge_ids: ['judge'],
    });
    state = 'draft';
    return route.fulfill({ json: award(), status: 201 });
  });
  await page.route('**/api/admin/awards/craft/*', (route) => {
    const action = new URL(route.request().url()).pathname.split('/').pop()!;
    actions.push(action);
    state = { open: 'open', close: 'closed', publish: 'published' }[action]!;
    return route.fulfill({ json: award() });
  });
  await page.goto('/admin/awards/');
  await page.getByLabel('Award title').fill(category.title);
  await page.getByLabel('Review criteria').fill(category.criteria);
  await page.getByRole('radio', { name: 'Assigned jury' }).check();
  await page.getByRole('checkbox', { name: 'Ada' }).check();
  await page.getByRole('button', { name: 'Save draft' }).click();
  await page.getByRole('button', { name: 'Open voting' }).click();
  await expect(page.getByRole('button', { name: 'Publish winners' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Close voting' }).click();
  await page.getByRole('button', { name: 'Confirm close' }).click();
  await expect(page.locator('main')).toContainText(nomination.title);
  expect(actions).toEqual(['open', 'close']);
  await page.getByRole('button', { name: 'Publish winners' }).click();
  await page.getByRole('button', { name: 'Confirm publication' }).click();
  await expect(page.locator('main')).toContainText('Published');
  expect(actions).toEqual(['open', 'close', 'publish']);
});
