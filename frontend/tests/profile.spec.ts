/**
 * E2E for the profile: a name and a photo set in Settings, then seen by the
 * person you travel with — on the trip's collaborators list and on the
 * presence badge — and refused to someone you do not travel with.
 */

import { fileURLToPath } from 'node:url';
import { test, expect, type Browser, type Page } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import { signInPage } from './support/session';

test.use({ serviceWorkers: 'block' });

const OWNER = ACCOUNTS.profileOwner;
const PARTNER = ACCOUNTS.profilePartner;
const STRANGER = ACCOUNTS.profileStranger;
const FRESH = ACCOUNTS.profileFresh;
const THEMED = ACCOUNTS.profileTheme;
const PHOTO = fileURLToPath(new URL('./fixtures/profile-photo.jpg', import.meta.url));

async function personPage(browser: Browser, who: { username: string; password: string }): Promise<Page> {
  const ctx = await browser.newContext({ serviceWorkers: 'block' });
  const page = await ctx.newPage();
  await signInPage(page, who.username, who.password);
  return page;
}

test('a name and photo set in Settings are what the person you travel with sees', async ({ browser }) => {
  test.setTimeout(60_000);
  const owner = await personPage(browser, OWNER);
  const partner = await personPage(browser, PARTNER);
  const stranger = await personPage(browser, STRANGER);
  try {
    // A clean profile, so a second run against the same server starts alike.
    expect((await partner.request.patch('/api/profile', { data: { display_name: null } })).ok()).toBeTruthy();
    expect((await partner.request.delete('/api/profile/avatar')).ok()).toBeTruthy();

    // The partner sets a name and a photo.
    await partner.goto('/#/settings');
    const profile = partner.getByTestId('profile');
    await expect(profile).toBeVisible({ timeout: 15_000 });
    await profile.locator('#profile-name').fill('Bárbara E2E');
    await profile.locator('button[type=submit]').click();
    await partner.getByTestId('profile-photo-input').setInputFiles(PHOTO);
    // Framed in the window: drag a little, zoom in, use it.
    const cropper = partner.getByTestId('avatar-cropper');
    await expect(cropper).toBeVisible();
    // In the middle of the screen (a global margin reset once put it in a corner).
    const size = partner.viewportSize()!;
    const at = (await cropper.boundingBox())!;
    expect(Math.abs(at.x + at.width / 2 - size.width / 2)).toBeLessThan(4);
    expect(Math.abs(at.y + at.height / 2 - size.height / 2)).toBeLessThan(4);
    const view = cropper.locator('.cropper-view');
    const box = (await view.boundingBox())!;
    await partner.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await partner.mouse.down();
    await partner.mouse.move(box.x + box.width / 2 - 40, box.y + box.height / 2, { steps: 5 });
    await partner.mouse.up();
    await cropper.locator('input[type=range]').fill('2');
    // (The framed square going out with the file is ProfilePanel.test.ts's:
    // Playwright does not expose a multipart body that carries a file.)
    const sent = partner.waitForResponse((r) => r.url().endsWith('/api/profile/avatar') && r.request().method() === 'PUT');
    await cropper.getByRole('button').last().click();
    expect((await sent).status()).toBe(200);
    await expect(cropper).toHaveCount(0);
    await expect(profile.getByTestId('avatar').locator('img')).toBeVisible({ timeout: 10_000 });
    const me = await (await partner.request.get('/api/auth/me')).json();
    expect(me.display_name).toBe('Bárbara E2E');
    expect(me.avatar_version).toBeTruthy();

    // A stranger cannot fetch it.
    expect((await stranger.request.get(`/api/users/${me.id}/avatar`)).status()).toBe(404);

    // The owner shares a trip with the partner, who accepts.
    const created = await owner.request.post('/api/trips', {
      data: { name: 'E2E profile', planned_start_date: '2027-06-01', planned_end_date: '2027-06-03' },
    });
    const tripId = (await created.json()).id as string;
    expect((await owner.request.post(`/api/trips/${tripId}/share`, { data: { username: PARTNER.username } })).ok()).toBeTruthy();
    const invitations = (await (await partner.request.get('/api/trips/invitations')).json()) as { id: number; trip_id: string }[];
    const invitation = invitations.find((i) => i.trip_id === tripId)!;
    expect((await partner.request.post(`/api/trips/invitations/${invitation.id}/accept`)).ok()).toBeTruthy();

    // Now the owner sees the photo (the fetch is allowed) and the name.
    expect((await owner.request.get(`/api/users/${me.id}/avatar`)).status()).toBe(200);
    await partner.goto(`/#/trips/${tripId}/plan`);
    await owner.goto(`/#/trips/${tripId}`);
    const badge = owner.getByTestId('presence-badge');
    await expect(badge).toHaveAttribute('aria-label', /Bárbara E2E/, { timeout: 10_000 });
    await expect(badge.locator('img')).toBeVisible();
  } finally {
    await owner.context().close();
    await partner.context().close();
    await stranger.context().close();
  }
});

test('on a narrow phone the framing window is still a square that fits', async ({ browser }) => {
  const ctx = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 320, height: 640 } });
  const page = await ctx.newPage();
  try {
    await signInPage(page, STRANGER.username, STRANGER.password);
    await page.goto('/#/settings');
    await page.getByTestId('profile-photo-input').setInputFiles(PHOTO);
    const cropper = page.getByTestId('avatar-cropper');
    await expect(cropper.locator('img')).toBeVisible();
    const view = (await cropper.locator('.cropper-view').boundingBox())!;
    expect(Math.abs(view.width - view.height)).toBeLessThan(1);
    expect(view.x).toBeGreaterThanOrEqual(0);
    expect(view.x + view.width).toBeLessThanOrEqual(320);
    await cropper.getByRole('button').first().click();
  } finally {
    await ctx.close();
  }
});

test('signing in on a fresh browser shows the profile at once, without a reload', async ({ browser }) => {
  test.setTimeout(60_000);
  // Set up the profile through the API, from another browser.
  const setup = await personPage(browser, FRESH);
  try {
    await setup.request.patch('/api/profile', { data: { display_name: 'Fresh Login' } });
    const res = await setup.request.put('/api/profile/avatar', {
      multipart: {
        file: { name: 'me.jpg', mimeType: 'image/jpeg', buffer: (await import('node:fs')).readFileSync(PHOTO) },
      },
    });
    expect(res.ok()).toBeTruthy();
  } finally {
    await setup.context().close();
  }

  // A private window: nothing cached, signing in through the form.
  const ctx = await browser.newContext({ serviceWorkers: 'block' });
  const page = await ctx.newPage();
  try {
    await page.goto('/#/login');
    await page.locator('input[autocomplete="username"]').fill(FRESH.username);
    await page.locator('input[type="password"]').fill(FRESH.password);
    await page.locator('button[type="submit"]').first().click();
    await expect(page).toHaveURL(/#\/trips/, { timeout: 15_000 });
    // Settings opened by the app's own navigation: the same page load.
    await page.evaluate(() => (location.hash = '#/settings'));
    const profile = page.getByTestId('profile');
    await expect(profile.getByTestId('avatar').locator('img')).toBeVisible({ timeout: 10_000 });
    await expect(profile.locator('#profile-name')).toHaveValue('Fresh Login');
  } finally {
    await ctx.close();
  }
});

test('the theme chosen in Settings follows the account to a fresh browser', async ({ browser }) => {
  test.setTimeout(60_000);
  const first = await personPage(browser, THEMED);
  try {
    await first.goto('/#/settings');
    await expect(first.getByTestId('profile')).toBeVisible({ timeout: 15_000 });
    const saved = first.waitForResponse((r) => r.url().endsWith('/api/auth/me') && r.request().method() === 'PATCH');
    await first.locator('.theme-btn').nth(2).click(); // system, light, dark
    expect((await saved).ok()).toBeTruthy();
    await expect(first.locator('html')).toHaveAttribute('data-theme', 'dark');
  } finally {
    await first.context().close();
  }

  // A private window: no stored theme, signing in through the form.
  const ctx = await browser.newContext({ serviceWorkers: 'block', colorScheme: 'light' });
  const page = await ctx.newPage();
  try {
    await page.goto('/#/login');
    await expect(page.locator('html')).not.toHaveAttribute('data-theme', 'dark');
    await page.locator('input[autocomplete="username"]').fill(THEMED.username);
    await page.locator('input[type="password"]').fill(THEMED.password);
    await page.locator('button[type="submit"]').first().click();
    await expect(page).toHaveURL(/#\/trips/, { timeout: 15_000 });
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  } finally {
    // Back to 'system', so the other specs see the default.
    await page.request.patch('/api/auth/me', { data: { theme: 'system' } });
    await ctx.close();
  }
});
