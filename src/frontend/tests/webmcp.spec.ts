import { expect, test, type Page } from '@playwright/test';

test.skip(!process.env.HACKRITUAL_TEST_EVENT, 'Requires an isolated event from run_journeys.py.');
test.use({
  launchOptions: {
    executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
    args: ['--enable-features=WebMCP,WebMCPTesting', '--enable-blink-features=WebMCP,WebMCPTesting'],
  },
});

// Prefer the browser's real consumer APIs. Older CI Chromium builds get a
// registry in the test page only. Production never installs a polyfill.
async function consumer(page: Page) {
  await page.addInitScript(() => {
    const host = document as any;
    const legacy = (navigator as any).modelContextTesting;
    const tools = new Map();
    const native = host.modelContext?.getTools ? 'document' : legacy ? 'navigator' : 'test';
    if (native === 'test') {
      Object.defineProperty(document, 'modelContext', {
        value: {
          registerTool(tool: any, { signal }: { signal: AbortSignal }) {
            if (tools.has(tool.name)) throw new Error('Duplicate registration');
            tools.set(tool.name, tool);
            signal.addEventListener('abort', () => tools.delete(tool.name), { once: true });
          },
          getTools: () => Array.from(tools.values()),
          executeTool: (tool: any, input: any, options: any) => tool.execute(input, options),
        },
      });
    }
    host.testApi = native;
    host.list = async () => {
      const items = legacy ? legacy.listTools() : await host.modelContext.getTools();
      return items.map((t: any) => t.name).sort();
    };
    host.invoke = async (name: string, input: object) => {
      const ctx = host.modelContext;
      const tool = !legacy && (await ctx.getTools()).find((t: any) => t.name === name);
      host.abortTool = new AbortController();
      try {
        const output = legacy
          ? await legacy.executeTool(name, JSON.stringify(input))
          : await ctx.executeTool(tool, input, { signal: host.abortTool.signal });
        return typeof output === 'string' ? JSON.parse(output) : output;
      } catch (error) {
        return { ok: false, error: String(error) };
      }
    };
  });
}

const list = (page: Page) => page.evaluate(() => (document as any).list());
const call = (page: Page, name: string, input = {}) =>
  page.evaluate(({ name, input }) => (document as any).invoke('hackritual_' + name, input), {
    name,
    input,
  });

test('browser tools enforce session, review and the sealed revision', async ({
  page,
  request,
  baseURL,
}, testInfo) => {
  test.setTimeout(90_000);
  expect(new URL(baseURL!).hostname).toBe('127.0.0.1');
  expect((await (await request.get('/api/event')).json()).id).toBe(process.env.HACKRITUAL_TEST_EVENT);
  const keeper = { password: process.env.ADMIN_PASSWORD };
  expect((await request.post('/api/auth/login', { data: keeper })).ok()).toBeTruthy();
  expect((await request.post('/api/admin/event/state', { data: { state: 'OPEN' } })).ok()).toBeTruthy();
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await consumer(page);
  await page.goto('/');
  const api = await page.evaluate(() => (document as any).testApi);
  console.log('WebMCP API:', api);
  if (process.env.HACKRITUAL_NATIVE_WEBMCP) expect(api).toBe(process.env.HACKRITUAL_NATIVE_WEBMCP);
  await expect.poll(() => list(page)).toContain('hackritual_event');
  const tools = await list(page);
  expect(tools).not.toContain('hackritual_my_entries');
  expect(tools).not.toContain('hackritual_keeper_summary');
  expect((await call(page, 'event')).data.actions.submit).toBe(true);
  expect((await call(page, 'projects')).data).toEqual([]);
  expect((await call(page, 'leaderboard')).data.entries).toEqual([]);

  const application = await page.request.post('/api/applications', {
    data: { name: 'Delia', email: 'delia@example.com' },
  });
  const id = (await application.json()).id;
  const admitted = await request.post('/api/admin/applications/' + id + '/approve');
  const password = (await admitted.json()).user.access_password;
  await page.goto('/signin/');
  const field = page.locator('main input[type=password]');
  await field.fill(password);
  await field.press('Enter');
  await expect.poll(() => list(page)).toContain('hackritual_my_entries');
  const mine = await call(page, 'my_entries');
  expect(JSON.stringify(mine)).not.toContain('delia@example.com');
  expect(JSON.stringify(mine)).not.toContain(password);
  const participant_id = mine.data.participants[0].id;
  const proposal = {
    title: 'Sundial',
    description: 'A public clock',
    participant_id,
    request_id: 'clock-proposal-1',
  };
  const dialog = page.getByRole('dialog');
  const proposalCall = call(page, 'propose_project', proposal);
  await expect(dialog).toContainText('Sundial');
  await dialog.getByRole('button', { name: 'Publish proposal' }).click();
  const project = (await proposalCall).data;
  expect(project.id).toBeTruthy();

  const entry = {
    project_id: project.id,
    participant_id,
    request_id: 'clock-draft-1',
    title: 'First shadow',
    result: 'Noon',
  };
  await page.setViewportSize({ width: 375, height: 768 });
  const cancel = call(page, 'save_draft', entry);
  await expect(dialog).toContainText('First shadow');
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused();
  await page.keyboard.press('Escape');
  expect((await cancel).ok).toBe(false);
  expect((await call(page, 'my_entries')).data.submissions).toHaveLength(0);
  if (api === 'document') {
    const interrupted = call(page, 'save_draft', entry);
    await expect(dialog).toBeVisible();
    await page.evaluate(() => (document as any).abortTool.abort());
    expect((await interrupted).ok).toBe(false);
    await expect(dialog).toHaveCount(0);
    expect((await call(page, 'my_entries')).data.submissions).toHaveLength(0);
  }
  const draftCall = call(page, 'save_draft', entry);
  await dialog.getByRole('button', { name: 'Save draft' }).click();
  const draft = (await draftCall).data;
  expect(draft.status).toBe('draft');
  const again = call(page, 'save_draft', entry);
  await dialog.getByRole('button', { name: 'Save draft' }).click();
  expect((await again).data.id).toBe(draft.id);
  expect((await call(page, 'my_entries')).data.submissions).toHaveLength(1);

  const submission_id = draft.id;
  const handIn = call(page, 'finalize_submission', { submission_id });
  await expect(dialog).toContainText('Noon');
  const update = await page.request.patch('/api/submissions/' + submission_id, {
    data: { result: 'Sunrise', payload_json: '{"private":"instrument readings"}' },
  });
  expect(update.ok()).toBeTruthy();
  await dialog.getByRole('button', { name: 'Hand in final' }).click();
  expect((await handIn).status).toBe(409);
  const retry = call(page, 'finalize_submission', { submission_id });
  await expect(dialog).toContainText('Sunrise');
  await expect(dialog).not.toContainText('instrument readings');
  await expect(dialog).toBeInViewport();
  await page.screenshot({ path: testInfo.outputPath('webmcp-mobile-review.png') });
  await dialog.getByRole('button', { name: 'Hand in final' }).click();
  const receipt = await retry;
  expect(receipt.data.status).toBe('final');
  expect(JSON.stringify(receipt)).not.toContain('instrument readings');
  expect((await call(page, 'leaderboard')).data.entries).toHaveLength(1);

  const changed = call(page, 'save_draft', { ...entry, request_id: 'clock-draft-2' });
  await expect(dialog).toContainText('First shadow');
  await page.request.post('/api/auth/login', { data: keeper });
  await dialog.getByRole('button', { name: 'Save draft' }).click();
  expect((await changed).ok).toBe(false);
  expect((await (await request.get('/api/admin/dashboard')).json()).metrics.submissions_total).toBe(1);
  await page.goto('/admin/');
  await expect.poll(() => list(page)).toContain('hackritual_keeper_summary');
  const summary = await call(page, 'keeper_summary');
  expect(summary.data.metrics.submissions_total).toBe(1);
  expect(JSON.stringify(summary)).not.toContain('recent_audit');
  expect((await call(page, 'preview_export')).data.counts.submissions).toBe(1);
  const archive = call(page, 'create_public_export');
  await dialog.getByRole('button', { name: 'Create public ZIP' }).click();
  const ready = await archive;
  expect(ready.data.redaction_mode).toBe('public');
  expect((await request.get(ready.data.download_url)).ok()).toBeTruthy();
  const close = call(page, 'set_registration', { open: false });
  await dialog.getByRole('button', { name: 'Close registration' }).click();
  expect((await close).data.config.registration_open).toBe(false);
  // Keepers can issue an agent after public registration closes. This page
  // must still hide the key after dismissal and identify the solo participant.
  await page.goto('/admin/agents/');
  await expect(page.locator('main')).toContainText('HACKRITUAL_API_URL');
  await page.getByLabel('Agent name').fill('Clock keeper');
  await page.getByRole('button', { name: /mint agent/i }).click();
  const delivery = page.getByRole('region', { name: 'Agent credential' });
  await expect(delivery).toContainText('Participant ID');
  const token = await delivery.locator('pre').innerText();
  expect(token).toMatch(/^ak_/);
  const identity = await request.get('/api/agent/me', { headers: { 'X-API-Key': token } });
  await expect(delivery).toContainText((await identity.json()).participant_id);
  expect(JSON.stringify(await call(page, 'keeper_summary'))).not.toContain(token);
  await delivery.getByRole('button', { name: /dismiss/i }).click();
  await expect(page.locator('main')).not.toContainText(token);
  await page.request.post('/api/auth/logout');
  await page.goto('/');
  await expect.poll(() => list(page)).toEqual(tools);
  expect(errors).toEqual([]);
});

test('the site works when the embedder blocks browser tools', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.addInitScript(() => {
    Object.defineProperty(document, 'modelContext', {
      get() {
        throw new DOMException('Tools disabled by host', 'SecurityError');
      },
    });
  });
  await page.goto('/docs/#agents');
  await expect(page.locator('#agents')).toContainText('/hackritual:participate');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(errors).toEqual([]);
});
