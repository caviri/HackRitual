import { expect, test, type Page } from '@playwright/test';

// This spec creates accounts and seals a complete event. The disposable
// runner checks the event identity and starts the only allowed test target.
test.skip(!process.env.HACKRITUAL_TEST_EVENT, 'Run tools/tests/run_journeys.py on a disposable database.');

async function signIn(page: Page, key: string) {
  await page.goto('/signin/');
  const field = page.locator('main input[type=password]');
  await field.fill(key);
  await field.press('Enter');
  await expect(page.locator('main a[href="/overview/"]')).toBeVisible();
}

async function transition(keeper: Page, label: string, state: string) {
  await keeper.goto('/admin/');
  keeper.once('dialog', dialog => dialog.accept());
  await keeper.getByRole('button', { name: label }).press('Enter');
  await expect(keeper.locator('main')).toContainText(`The ritual moved to ${state}.`);
  const event = await keeper.request.get('/api/event');
  expect((await event.json()).state).toBe(state);
}

async function register(person: Page, keeper: Page, name: string, loseReceipt = false) {
  const email = name.toLowerCase() + '@example.com';
  if (loseReceipt) {
    // Commit through the real API, then drop the response before the UI sees it.
    await person.route('**/api/applications', async route => {
      const created = await route.fetch();
      expect(created.status()).toBe(201);
      await route.abort('connectionreset');
    }, { times: 1 });
  }
  await person.goto('/apply/');
  await person.getByLabel('name', { exact: true }).fill(name);
  await person.getByLabel('email', { exact: true }).fill(email);
  await person.getByRole('button', { name: /file the petition/i }).press('Enter');
  if (loseReceipt) {
    await expect(person.locator('main').getByRole('alert')).toBeVisible();
    await expect(person.getByLabel('email', { exact: true })).toHaveValue(email);
    await person.getByRole('button', { name: /retry petition/i }).click();
  }
  await expect(person.locator('main')).toContainText(/receipt · [a-f0-9-]+/);

  await keeper.goto('/admin/applications/');
  const row = keeper.locator('main li').filter({ has: keeper.getByRole('heading', { name, exact: true }) });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText(email);
  await row.getByRole('button', { name: /approve$/i }).press('Enter');
  const delivery = keeper.getByRole('region', { name: /deliver access keys/i });
  const key = await delivery.locator('code').innerText();
  expect(key).toMatch(/^[a-z]+-[a-z]+-\d{4}$/);
  await keeper.reload();
  await keeper.getByRole('button', { name: /approved/i }).click();
  await expect(keeper.locator('main')).not.toContainText(key);
  await signIn(person, key);
  const who = await person.request.get('/api/auth/me');
  expect((await who.json()).email).toBe(email);
}

test('keeper and two teammates run one live event from application through publication', async ({
  browser, baseURL, request,
}, testInfo) => {
  test.setTimeout(90_000);
  expect(new URL(baseURL!).hostname).toBe('127.0.0.1');
  const event = await request.get('/api/event');
  expect((await event.json()).id).toBe(process.env.HACKRITUAL_TEST_EVENT);
  const keeper = await browser.newPage({ baseURL, viewport: { width: 1366, height: 900 } });
  const captain = await browser.newPage({ baseURL, viewport: { width: 1280, height: 820 } });
  const member = await browser.newPage({ baseURL, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  try {
    const errors: string[] = [];
    for (const page of [keeper, captain, member]) {
      page.setDefaultTimeout(12_000);
      page.on('pageerror', (e) => errors.push(e.message));
    }
    await signIn(keeper, process.env.ADMIN_PASSWORD!);
    await transition(keeper, 'open the gates', 'OPEN');
    await register(captain, keeper, 'Mira', true);
    await register(member, keeper, 'Ben');
    const roster = await keeper.request.get('/api/admin/roster');
    expect((await roster.json()).totals.confirmed).toBe(2);

    await captain.goto('/teams/new/');
    await captain.getByLabel(/team name/i).fill('Blue Herons');
    await captain.getByRole('button', { name: /summon the team/i }).click();
    await expect(captain.locator('main')).toContainText('receipt ·');
    const invite = (await captain.locator('main').innerText()).match(/invite code\s+([A-Z0-9]{8})/i);
    expect(invite).toBeTruthy();
    const menuToggle = member.getByRole('button', { name: /event menu/i });
    await menuToggle.press('Enter');
    const menu = member.getByRole('navigation', { name: 'Event menu' });
    await expect(menu.getByRole('link', { name: 'profile' })).toBeVisible();
    await expect(menu.getByRole('button', { name: 'sign out' })).toBeVisible();
    await expect(menu.getByRole('link', { name: /admin/i })).toHaveCount(0);
    await member.keyboard.press('Escape');
    await expect(menu).toBeHidden();
    await expect(menuToggle).toBeFocused();
    await menuToggle.click();
    await menu.getByRole('link', { name: 'teams', exact: true }).click();
    await expect(menu).toBeHidden();
    await expect(member).toHaveURL(/\/teams\/$/);
    await member.getByLabel(/invite code/i).fill(invite![1]);
    await member.getByRole('button', { name: 'join team' }).click();
    await expect(member.locator('main')).toContainText('Joined Blue Herons');

    await captain.goto('/projects/new/');
    await captain.getByRole('radio', { name: /Blue Herons/i }).check();
    await captain.getByLabel(/title/i).fill('Dawn timetable');
    await captain.getByLabel(/description/i).fill('New connections for the morning service.');
    await captain.getByRole('button', { name: /propose/i }).click();
    await expect(captain.locator('main')).toContainText('receipt ·');

    await member.goto('/submissions/new/');
    await member.getByRole('radio', { name: /Blue Herons/i }).check();
    await member.getByRole('button', { name: /Dawn timetable/ }).click();
    await member.getByPlaceholder('first working slice').fill('First route');
    await member.getByRole('button', { name: /save draft/i }).click();
    await expect(member.locator('main')).toContainText('receipt ·');
    await member.getByRole('link', { name: /open draft/i }).click();
    await expect(member.locator('main form').getByLabel('description')).toBeEditable();
    const sid = new URL(member.url()).searchParams.get('id');
    const subPath = `/api/submissions/${sid}`;
    expect((await request.get(subPath)).status()).toBe(404);
    await captain.goto('/overview/');
    await captain.getByRole('link', { name: 'First route' }).click();
    await captain.getByLabel('Attach private evidence').setInputFiles({
      name: 'private-notes.txt', mimeType: 'text/plain', buffer: Buffer.from('Only our team can read this'),
    });
    const file = captain.getByRole('link', { name: 'private-notes.txt' });
    await expect(file).toBeVisible();
    await expect(file.locator('..')).toContainText('private · text/plain');
    const href = await file.getAttribute('href');
    expect((await request.get(href!)).status()).toBe(401);
    await member.reload();
    await expect(member.getByRole('link', { name: 'private-notes.txt' })).toBeVisible();
    await member.locator('main form').getByLabel('description').fill('Ready for the morning shift.');
    member.once('dialog', dialog => dialog.accept());
    await member.getByRole('button', { name: /seal as final/i }).click();
    await expect(member.locator('main')).toContainText('Version 1 is final.');
    await member.reload();
    await expect(member.locator('main')).toContainText('Ready for the morning shift.');
    expect((await (await request.get(subPath + '/score')).json()).score_value).toBe(40);

    await expect.poll(() => member.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await member.screenshot({ path: testInfo.outputPath('final-entry-mobile.png'), fullPage: true });

    await transition(keeper, 'seal the forge', 'FROZEN');
    expect((await captain.request.patch(subPath, { data: { title: 'Late edit' } })).status()).toBe(409);
    await captain.reload();
    await expect(captain.getByRole('button', { name: /seal as final/i })).toHaveCount(0);
    await transition(keeper, 'inscribe the verdict', 'FINAL');
    await member.goto('/');
    await expect(member.locator('main')).toContainText('Dawn timetable');
    const standings = await (await request.get('/api/leaderboard')).json();
    const showcase = await (await request.get('/api/export/showcase.json')).json();
    expect(standings.entries).toHaveLength(1);
    expect(standings.entries[0].project.id).toBe(showcase.winners[0].id);
    expect(standings.entries[0].score).toBe(showcase.winners[0].score.value);
    expect(JSON.stringify(showcase)).not.toContain('private-notes.txt');
    expect((await keeper.request.post(`/api/admin/submissions/${sid}/rescore`)).status()).toBe(409);
    expect((await request.get(href!)).status()).toBe(401);
    await keeper.screenshot({ path: testInfo.outputPath('published-desktop.png'), fullPage: true });
    const page = await keeper.request.post('/api/pages', {
      data: { title: 'Station guide', visible: true, content: '## Departure\n\nMeet at **Platform 9**.\n\n[Time](/timeline/)' },
    });
    expect(page.status()).toBe(201);
    const { id, slug } = await page.json();
    const url = `/pages/${slug}/`;
    const pageApi = `/api/pages/${id}`;
    expect((await member.goto(url))?.status()).toBe(200);
    await expect(member.locator('main strong')).toHaveText('Platform 9');
    await expect(member.getByRole('link', { name: 'Time', exact: true })).toHaveAttribute('href', '/timeline/');
    expect((await keeper.request.patch(pageApi, { data: { title: 'Updated guide' } })).ok()).toBeTruthy();
    await member.reload();
    await expect(member.getByRole('heading', { name: 'Updated guide' })).toBeVisible();
    expect((await keeper.request.patch(pageApi, { data: { visible: false } })).ok()).toBeTruthy();
    expect((await request.get(url)).status()).toBe(404);
    expect((await request.get(`/api/pages/${slug}`)).status()).toBe(404);
    await transition(keeper, 'seal the record', 'ARCHIVED');
    expect(errors).toEqual([]);
  } finally {
    await Promise.all([keeper.close(), captain.close(), member.close()]);
  }
});
