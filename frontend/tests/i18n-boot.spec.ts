/**
 * A first visit on a slow connection: the language's strings arrive in a
 * chunk of their own, and the app used to render before it came — the sign-in
 * page threw "Cannot format a message without first setting the initial
 * locale" and the visitor got "This page didn't load." (seen in CI, where a
 * fresh browser is slow). The strings are held back here on purpose.
 */
import { test, expect } from '@playwright/test';

test.use({ serviceWorkers: 'block' });

test('a fresh browser waits for the language instead of failing to render', async ({ page }) => {
  await page.route(/\/assets\/en-[^/]+\.js$/, async (route) => {
    await new Promise((r) => setTimeout(r, 2500));
    await route.continue();
  });
  const errors: string[] = [];
  page.on('console', (m) => {
    if (m.text().includes('Page failed to render')) errors.push(m.text());
  });
  await page.goto('/#/login');
  await expect(page.locator('input[type="password"]')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("This page didn't load.")).toHaveCount(0);
  expect(errors).toEqual([]);
});
