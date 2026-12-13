import { expect, test } from '@playwright/test';

test('profile choices survive a failed save and remain independent of the portrait', async ({ page }) => {
  const me = {
    id: 'visitor', display_name: 'Mira', role: 'user', email: 'mira@example.org',
    publish_profile: false, publish_portrait: false, portrait: null, participants: [],
  };
  let attempts = 0;
  await page.route('**/api/auth/me', route => route.fulfill({ json: me }));
  await page.route('**/api/me/publication', route => {
    if (++attempts === 1) return route.abort('connectionreset');
    Object.assign(me, route.request().postDataJSON());
    return route.fulfill({ json: me });
  });
  await page.goto('/profile/');
  const profile = page.getByRole('checkbox', { name: /display name/i });
  const portrait = page.getByRole('checkbox', { name: /portrait/i });
  const save = page.getByRole('button', { name: 'Save visibility' });
  await expect(profile).not.toBeChecked({ timeout: 3000 });
  await expect(portrait).not.toBeChecked();
  await profile.focus();
  await page.keyboard.press('Space');
  await save.click();
  await expect(page.locator('main').getByRole('alert')).toContainText('could not confirm');
  await expect(profile).toBeChecked();
  await expect(save).toBeEnabled();
  await save.click();
  await expect(page.getByText('Visibility saved.')).toBeVisible();
  await page.reload();
  await expect(profile).toBeChecked();
  await expect(portrait).not.toBeChecked();
  await expect(save).toBeDisabled();
});
