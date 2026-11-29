/**
 * E2E for planning together: two people with the same trip open see each
 * other's initial over the page, and a change one of them makes reaches the
 * other's planner without a reload. Two browser contexts, two accounts.
 */

import { test, expect, type Browser, type Page } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import { signInPage } from './support/session';

test.use({ serviceWorkers: 'block' });

const OWNER = ACCOUNTS.liveOwner;
const PARTNER = ACCOUNTS.livePartner;
const STRANGER = ACCOUNTS.liveStranger;

async function personPage(browser: Browser, who: { username: string; password: string }): Promise<Page> {
  const ctx = await browser.newContext({ serviceWorkers: 'block' });
  const page = await ctx.newPage();
  // Signed in before the app first loads, like every other spec: opening the
  // app signed out and then changing only the hash keeps that first boot.
  await signInPage(page, who.username, who.password);
  return page;
}

async function sharedTrip(owner: Page, partner: Page): Promise<string> {
  const created = await owner.request.post('/api/trips', {
    data: { name: 'E2E live', planned_start_date: '2027-05-20', planned_end_date: '2027-05-22' },
  });
  expect(created.ok()).toBeTruthy();
  const tripId = (await created.json()).id as string;
  expect((await owner.request.post(`/api/trips/${tripId}/share`, { data: { username: PARTNER.username } })).ok()).toBeTruthy();
  const invitations = (await (await partner.request.get('/api/trips/invitations')).json()) as { id: number; trip_id: string }[];
  const invitation = invitations.find((i) => i.trip_id === tripId);
  expect(invitation, 'the partner got no invitation').toBeDefined();
  expect((await partner.request.post(`/api/trips/invitations/${invitation!.id}/accept`)).ok()).toBeTruthy();
  return tripId;
}

test('two people on one trip see each other, and a change reaches the other planner', async ({ browser }) => {
  test.setTimeout(60_000);
  const owner = await personPage(browser, OWNER);
  const partner = await personPage(browser, PARTNER);
  const tripId = await sharedTrip(owner, partner);
  try {
    await owner.goto(`/#/trips/${tripId}/plan`);
    await partner.goto(`/#/trips/${tripId}`);

    // Each sees the other's initial, and only the other's. The owner opened
    // first, so the partner's arrival reaches them on their next heartbeat.
    const partnerBadge = owner.getByTestId('presence-badge');
    await expect(partnerBadge).toHaveText('E', { timeout: 10_000 });
    await expect(partnerBadge).toHaveAttribute('aria-label', new RegExp(PARTNER.username));
    await expect(partner.getByTestId('presence-badge')).toHaveAttribute('aria-label', new RegExp(OWNER.username), {
      timeout: 10_000,
    });

    // The partner adds an idea; the owner's planner shows it without a reload.
    const added = await partner.request.post(`/api/trips/${tripId}/plan/items`, {
      data: { title: 'Tram 28 at sunset', status: 'idea' },
    });
    expect(added.ok()).toBeTruthy();
    await expect(owner.getByText('Tram 28 at sunset').first()).toBeVisible({ timeout: 10_000 });

    // The trip page, whose sections load apart, offers a refresh instead.
    await owner.request.post(`/api/trips/${tripId}/plan/items`, { data: { title: 'Fado', status: 'idea' } });
    const banner = partner.getByTestId('changed-banner');
    await expect(banner).toContainText(OWNER.username, { timeout: 10_000 });

    // Someone not on the trip is refused by the server, never shown to the
    // others, and sees none of them.
    const stranger = await personPage(browser, STRANGER);
    try {
      const refused = await stranger.request.post(`/api/trips/${tripId}/presence`, { data: { tab: 'x', page: 'plan' } });
      expect(refused.status()).toBe(404);
      expect((await stranger.request.get(`/api/trips/${tripId}/plan`)).status()).toBe(404);
      await stranger.goto(`/#/trips/${tripId}/plan`);
      await expect(stranger.getByText('Tram 28 at sunset')).toHaveCount(0);
      await expect(stranger.getByTestId('presence-badge')).toHaveCount(0);
      await expect(owner.getByTestId('presence-badge')).toHaveCount(1);
      await expect(owner.getByTestId('presence-badge')).not.toHaveAttribute('aria-label', new RegExp(STRANGER.username));
    } finally {
      await stranger.context().close();
    }

    // Leaving takes you off the other's page.
    await partner.goto('about:blank');
    await expect(owner.getByTestId('presence-badge')).toHaveCount(0, { timeout: 10_000 });
  } finally {
    await owner.request.delete(`/api/trips/${tripId}`);
    await owner.context().close();
    await partner.context().close();
  }
});
