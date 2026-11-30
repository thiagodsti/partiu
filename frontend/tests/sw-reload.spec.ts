/**
 * The first visit must not reload the page: the service worker taking
 * control for the first time fires the same event an update does, and the
 * app used to reload on it — a visible flash on every first visit.
 */
import { test, expect } from '@playwright/test';

test.use({ serviceWorkers: 'allow' });

test('the first visit loads once, with no reload when the service worker takes over', async ({ page }) => {
  let navigations = 0;
  page.on('framenavigated', (frame) => {
    if (!frame.parentFrame()) navigations++;
  });
  await page.goto('/#/login');
  await page.waitForFunction(() => navigator.serviceWorker.controller !== null, null, { timeout: 15_000 });
  await page.waitForTimeout(1500); // a reload would follow the takeover
  expect(navigations).toBe(1);
});
