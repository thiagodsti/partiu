/**
 * E2E for offline use: the network really goes away (context.setOffline).
 *
 * The trip is downloaded while online; offline, the trip page still opens
 * from the offline copy, says it is offline, and takes a planner edit, which
 * waits in the outbox and reaches the server once the network is back.
 * The service worker is what answers offline, so unlike most specs this one
 * lets it run — and cuts the network with context.route, because
 * context.setOffline alone does not reach the worker's own fetches.
 */

import { test, expect, type BrowserContext, type Page } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import { signInPage } from './support/session';

const { username: USER, password: PASS } = ACCOUNTS.offlineUser;

// The service worker is what answers offline: it must run here.
test.use({ serviceWorkers: 'allow' });

async function goOffline(context: BrowserContext) {
  await context.route('**/*', (route) => route.abort('internetdisconnected'));
  await context.setOffline(true); // so navigator.onLine says so too
}

async function goOnline(context: BrowserContext) {
  await context.unrouteAll({ behavior: 'ignoreErrors' });
  await context.setOffline(false);
}

async function allAppFilesCached(page: Page): Promise<boolean> {
  return page.evaluate(async () => {
    const manifest = (await (await fetch('/asset-manifest.json')).json()) as Record<string, { file: string }>;
    for (const chunk of Object.values(manifest)) {
      if (!(await caches.match(`/${chunk.file}`))) return false;
    }
    return true;
  });
}

async function offlineCopyHas(page: Page, path: string): Promise<boolean> {
  return page.evaluate(async (p) => {
    const cache = await caches.open('partiu-api-offline');
    return !!(await cache.match(p));
  }, path);
}

test('a downloaded trip opens offline and an edit made there is sent when back online', async ({ page, context }) => {
  test.setTimeout(90_000);
  await signInPage(page, USER, PASS);
  const created = await page.request.post('/api/trips', {
    data: { name: 'E2E offline', start_date: '2027-05-20', end_date: '2027-05-22' },
  });
  const tripId = (await created.json()).id as string;
  const item = await page.request.post(`/api/trips/${tripId}/plan/items`, {
    data: { title: 'Belém Tower', date: '2027-05-20', status: 'idea' },
  });
  const itemId = (await item.json()).id as string;
  try {
    // Online: the app starts, the service worker takes over, the trip is downloaded.
    await page.goto(`/#/trips/${tripId}`);
    await expect(page.locator('.dc-title').first()).toHaveValue('Belém Tower', { timeout: 15_000 });
    await page.waitForFunction(() => navigator.serviceWorker.controller !== null, null, { timeout: 15_000 }).catch(
      async () => {
        await page.reload();
        await page.waitForFunction(() => navigator.serviceWorker.controller !== null, null, { timeout: 15_000 });
      },
    );
    await expect.poll(() => offlineCopyHas(page, `/api/trips/${tripId}/plan`), { timeout: 20_000 }).toBe(true);
    await expect.poll(() => offlineCopyHas(page, '/api/auth/me'), { timeout: 20_000 }).toBe(true);
    // Every file of the build is kept, pages never opened included.
    await expect.poll(() => allAppFilesCached(page), { timeout: 30_000 }).toBe(true);

    // Offline. Playwright's offline mode does not reach a service worker
    // (its fetches went through to the server), so every request the browser
    // makes — the worker's included — is also aborted as a lost connection.
    await goOffline(context);
    await page.reload();
    await expect(page.getByTestId('offline-banner')).toBeVisible({ timeout: 15_000 });
    await expect(page.locator('.dc-title').first()).toHaveValue('Belém Tower', { timeout: 15_000 });

    // Pages never opened online still load: their code was kept too.
    await page.goto(`/#/trips/${tripId}/plan`);
    await expect(page.getByText('Belém Tower').first()).toBeVisible({ timeout: 15_000 });
    await page.goto(`/#/trips/${tripId}/today?date=2027-05-20`);
    await expect(page.getByText('Belém Tower').first()).toBeVisible({ timeout: 15_000 });
    await page.goto(`/#/trips/${tripId}`);
    await expect(page.locator('.dc-title').first()).toHaveValue('Belém Tower', { timeout: 15_000 });

    // An edit made offline waits, and says so; the server has not seen it.
    await page.locator('.dc-dot').first().click();
    await expect(page.getByTestId('offline-banner')).toContainText(/1 change/);
    const meanwhile = await (await page.request.get(`/api/trips/${tripId}/plan`)).json();
    expect(meanwhile.items.find((i: { id: string }) => i.id === itemId)?.status).toBe('idea');

    // Back online: it is sent, and the server has it.
    await goOnline(context);
    await expect
      .poll(
        async () => {
          const plan = await (await page.request.get(`/api/trips/${tripId}/plan`)).json();
          return plan.items.find((i: { id: string }) => i.id === itemId)?.status;
        },
        { timeout: 20_000 },
      )
      .toBe('todo');
    await expect(page.getByTestId('offline-sending')).toHaveCount(0, { timeout: 15_000 });
  } finally {
    await goOnline(context);
    await page.request.delete(`/api/trips/${tripId}`);
  }
});
