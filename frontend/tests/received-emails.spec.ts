/**
 * E2E for the welcome card and the received-emails list.
 *
 * Someone with no trip yet sees the address to forward bookings to and what
 * became of each mail they sent there. The E2E server has no mail routing or
 * SMTP server (so no forwarding address), and the list is filled by the
 * collector's IMAP sync, covered by the backend suite: the endpoint is
 * answered in the browser here, as for the other server-side integrations.
 */

import { test, expect } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import { signInPage } from './support/session';

const USER = ACCOUNTS.welcomeUser;

// page.route only sees requests the service worker does not answer.
test.use({ serviceWorkers: 'block' });

const LIST = {
  forward_address: 'e2e_welcome_user@trips.example',
  items: [
    {
      message_id: '<latam@e2e>',
      subject: 'Important information about your trip',
      sender: 'LATAM <info@latam.example>',
      email_date: null,
      received_at: '2026-12-28T10:00:00+00:00',
      outcome: 'nothing',
      reason: 'incomplete_legs',
      detail: 'LA4519 FLN→ARN: missing departure or arrival time',
      trip_id: null,
      trip_name: null,
      seen: false,
    },
  ],
};

test('a guest with no trip is welcomed and told why a mail became nothing', async ({ page }) => {
  let seen = 0;
  await page.route('**/api/received-emails', (route) => route.fulfill({ json: LIST }));
  await page.route('**/api/received-emails/seen', (route) => {
    seen += 1;
    return route.fulfill({ status: 204 });
  });
  await page.route('**/api/received-emails/count', (route) => route.fulfill({ json: { count: 1 } }));

  await signInPage(page, USER.username, USER.password);
  await page.goto('/#/trips');

  const card = page.getByTestId('welcome-card');
  await expect(card).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId('welcome-address')).toHaveText(LIST.forward_address);
  await expect(page.getByTestId('received-item')).toContainText('Found flight LA4519 FLN→ARN');
  await expect.poll(() => seen).toBeGreaterThan(0);

  // The same list on its own page, reached from Settings.
  await page.goto('/#/received-emails');
  await expect(page.getByTestId('received-item')).toContainText('purchase confirmation');

  // Read it: remove it from the list.
  let dismissed: unknown = undefined;
  await page.route('**/api/received-emails/dismiss', async (route) => {
    dismissed = route.request().postDataJSON();
    await route.fulfill({ status: 204 });
  });
  await page.getByTestId('received-dismiss').click();
  await expect(page.getByTestId('received-item')).toHaveCount(0);
  expect(dismissed).toEqual({ message_ids: ['<latam@e2e>'] });
});

test('without a forwarding address the plain empty state stays', async ({ page }) => {
  await signInPage(page, USER.username, USER.password);
  await page.goto('/#/trips');
  await expect(page.getByText('No upcoming flights')).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId('welcome-card')).toHaveCount(0);
});
