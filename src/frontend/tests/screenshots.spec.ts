import { test, expect, Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

/**
 * Screenshot battery — every route × every stage × every theme.
 *
 * Writes PNGs to tests/__screenshots__/ so the gallery survives across runs.
 * Run against an explicit static demo or a server with demo stages enabled.
 * Verify the requested stage and theme after hydration before capturing pixels.
 */

const ROUTES = [
  '/',
  '/overview/',
  '/projects/',
  '/projects/3/',
  '/teams/',
  '/teams/the_owls/',
  '/participants/',
  '/participants/ada.cole/',
  '/submissions/',
  '/timeline/',
  '/tracks/data-science/',
  '/pages/',
  '/admin/',
  '/admin/tracks/',
  '/admin/phases/',
  '/admin/pages/',
  '/projects/new/',
  '/teams/new/',
  '/signin/',
];

const STAGES = ['DRAFT', 'OPEN', 'FROZEN', 'FINAL', 'ARCHIVED'] as const;
const THEMES = ['hacker-solarpunk', 'paper-grimoire'] as const;

const OUT = path.join(__dirname, '__screenshots__');
fs.mkdirSync(OUT, { recursive: true });

async function applyTheme(page: Page, theme: string) {
  await page.evaluate(
    (t: string) => {
      document.documentElement.setAttribute('data-theme', t);
      window.localStorage.setItem('hackritual:theme', t);
    },
    theme,
  );
}

async function settle(page: Page) {
  // network idle plus a beat for the staggered ritual-log reveal animation
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(500);
}

for (const route of ROUTES) {
  for (const stage of STAGES) {
    for (const theme of THEMES) {
      const slug =
        route.replace(/^\//, '').replace(/\/$/, '').replace(/\//g, '__') || 'index';
      const name = `${slug}__${stage}__${theme}.png`;

      test(`${route} · ${stage} · ${theme}`, async ({ page }) => {
        const errors: string[] = [];
        page.on('pageerror', (error) => errors.push(error.message));
        const response = await page.goto(`${route}?stage=${stage}`);
        expect(response?.status()).toBe(200);
        await applyTheme(page, theme);
        expect((await page.reload())?.status()).toBe(200);
        await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
        await expect(page.getByRole('button', { name: new RegExp(`^${stage}$`, 'i') }))
          .toHaveAttribute('aria-pressed', 'true');
        await expect(page.locator('main')).toBeVisible();
        await expect(page.locator('main')).toContainText(/\S/);
        await settle(page);
        await expect(page.locator('main')).not.toContainText(/application error|page could not be found/i);
        await page.screenshot({
          path: path.join(OUT, name),
          fullPage: true,
        });
        expect(errors).toEqual([]);
      });
    }
  }
}
