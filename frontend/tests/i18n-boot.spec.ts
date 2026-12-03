/**
 * A first visit on a slow or broken connection. A language's strings come in
 * a chunk of their own, and the app used to render before it arrived — the
 * sign-in page threw "Cannot format a message without first setting the
 * initial locale" and the visitor got "This page didn't load." (seen in CI,
 * where a fresh browser is slow). English is now in the main bundle and the
 * app waits for the chosen language before mounting.
 */
import { test, expect, type Page } from '@playwright/test';

test.use({ serviceWorkers: 'block' });

function watchRenderErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('console', (m) => {
    if (m.text().includes('Page failed to render')) errors.push(m.text());
  });
  return errors;
}

async function portugueseStored(page: Page) {
  await page.addInitScript(() => localStorage.setItem('locale', 'pt-BR'));
}

test('a slow language waits instead of failing to render', async ({ page }) => {
  await portugueseStored(page);
  let delayed = 0;
  await page.route(/\/assets\/pt-BR-[^/]+\.js$/, async (route) => {
    delayed++;
    await new Promise((r) => setTimeout(r, 2500));
    await route.continue();
  });
  const errors = watchRenderErrors(page);
  await page.goto('/#/login');
  await expect(page.locator('input[type="password"]')).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('button[type="submit"]').first()).toHaveText(/Entrar/);
  // A renamed chunk would skip the delay and pass for the wrong reason.
  expect(delayed).toBeGreaterThan(0);
  expect(errors).toEqual([]);
});

test('a language that fails to load falls back to English', async ({ page }) => {
  await portugueseStored(page);
  let aborted = 0;
  await page.route(/\/assets\/pt-BR-[^/]+\.js$/, (route) => {
    aborted++;
    return route.abort('internetdisconnected');
  });
  const errors = watchRenderErrors(page);
  await page.goto('/#/login');
  await expect(page.locator('input[type="password"]')).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('button[type="submit"]').first()).toHaveText(/Sign In/);
  await expect(page.getByText("This page didn't load.")).toHaveCount(0);
  // A renamed chunk would load Portuguese normally and pass for the wrong reason.
  expect(aborted).toBeGreaterThan(0);
  expect(errors).toEqual([]);
});
