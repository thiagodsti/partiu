import { test, expect } from '@playwright/test';

/**
 * Sign-in through an OpenID Connect provider, as the login page offers it.
 *
 * CI's server has no provider configured, so the first test asserts the
 * contract against the real server (no button, no flow), and the rest answer
 * `/api/auth/public-config` and `/api/auth/oidc/*` in the browser — the
 * provider itself is a stub page, never a real one. The full flow, provider
 * included, is covered by backend/tests/auth/test_api_oidc.py.
 */

const BASE_URL = 'http://localhost:8000';
const PROVIDER = 'https://id.example.test';

test.use({ serviceWorkers: 'block' });

const enabledConfig = {
  demo: false,
  demo_username: '',
  demo_password: '',
  oidc_enabled: true,
  oidc_provider_name: 'Pocket ID',
};

test('the provider button is shown iff the server offers it', async ({ page }) => {
  const config = await (await page.request.get(`${BASE_URL}/api/auth/public-config`)).json();
  await page.goto(`${BASE_URL}/#/login`);
  await expect(page.locator('#login-username')).toBeVisible();

  const button = page.getByTestId('oidc-signin');
  if (!config.oidc_enabled) {
    await expect(button).toHaveCount(0);
    const start = await page.request.post(`${BASE_URL}/api/auth/oidc/start`, {
      data: { purpose: 'login', handoff: false },
    });
    expect(start.status()).toBe(404);
    return;
  }
  await expect(button).toBeVisible();
});

test('a browser leaves for the provider', async ({ page }) => {
  await page.route('**/api/auth/public-config', (route) => route.fulfill({ json: enabledConfig }));
  await page.route('**/api/auth/oidc/start', (route) =>
    route.fulfill({
      json: { authorization_url: `${PROVIDER}/authorize?state=abc`, confirm_code: null },
    }),
  );
  await page.route(`${PROVIDER}/**`, (route) =>
    route.fulfill({ contentType: 'text/html', body: '<h1>Provider</h1>' }),
  );

  await page.goto(`${BASE_URL}/#/login`);
  const button = page.getByTestId('oidc-signin');
  await expect(button).toHaveText('Sign in with Pocket ID');
  await button.click();
  await expect(page).toHaveURL(`${PROVIDER}/authorize?state=abc`);
});

test('the reason a provider sign-in failed is shown on return', async ({ page }) => {
  await page.route('**/api/auth/public-config', (route) => route.fulfill({ json: enabledConfig }));
  await page.goto(`${BASE_URL}/#/login?oidc_error=not_linked`);
  await expect(page.locator('.oidc-error')).toContainText('No account here is connected');
  // The marker survives the boot check that sends a signed-out visitor to #/login.
  await expect(page).toHaveURL(/oidc_error=not_linked/);
});

test('the installed app shows the code to confirm and can cancel', async ({ page }) => {
  // The home-screen app: display-mode standalone.
  await page.addInitScript(() => {
    const original = window.matchMedia.bind(window);
    window.matchMedia = (query: string) =>
      query.includes('display-mode: standalone')
        ? ({ matches: true, media: query, addEventListener() {}, removeEventListener() {} } as unknown as MediaQueryList)
        : original(query);
  });
  await page.route('**/api/auth/public-config', (route) => route.fulfill({ json: enabledConfig }));
  let started: unknown = null;
  await page.route('**/api/auth/oidc/start', async (route) => {
    started = route.request().postDataJSON();
    await route.fulfill({
      json: { authorization_url: `${PROVIDER}/authorize?state=abc`, confirm_code: '4821' },
    });
  });
  await page.route('**/api/auth/oidc/poll', (route) =>
    route.fulfill({ status: 202, json: { status: 'pending' } }),
  );
  await page.context().route(`${PROVIDER}/**`, (route) =>
    route.fulfill({ contentType: 'text/html', body: '<h1>Provider</h1>' }),
  );

  await page.goto(`${BASE_URL}/#/login`);
  const popup = page.waitForEvent('popup');
  await page.getByTestId('oidc-signin').click();
  await popup;
  expect(started).toEqual({ purpose: 'login', handoff: true });

  const panel = page.getByTestId('oidc-handoff');
  await expect(panel).toContainText('4821');
  await panel.getByRole('button').click();
  await expect(panel).toHaveCount(0);
  await expect(page.getByTestId('oidc-signin')).toBeVisible();
});

test('with password sign-in off, the provider button is the whole page', async ({ page }) => {
  await page.route('**/api/auth/public-config', (route) =>
    route.fulfill({ json: { ...enabledConfig, password_login: false } }),
  );
  await page.goto(`${BASE_URL}/#/login`);
  const button = page.getByTestId('oidc-signin');
  await expect(button).toHaveText('Sign in with Pocket ID');
  await expect(button).toHaveClass(/btn-primary/);
  await expect(page.locator('#login-username')).toHaveCount(0);
  await expect(page.locator('#login-password')).toHaveCount(0);
  await expect(page.locator('.oidc-divider')).toHaveCount(0);
});

test('without a provider the password form stays, whatever the flag says', async ({ page }) => {
  await page.route('**/api/auth/public-config', (route) =>
    route.fulfill({ json: { ...enabledConfig, oidc_enabled: false, password_login: false } }),
  );
  await page.goto(`${BASE_URL}/#/login`);
  await expect(page.locator('#login-username')).toBeVisible();
  await expect(page.getByTestId('oidc-signin')).toHaveCount(0);
});
