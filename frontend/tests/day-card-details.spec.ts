/**
 * E2E for the trip page's day cards: an item can get a time and a place
 * without opening the planner.
 *
 * Typing "07:20 Muralha" sets the time, as on the planner; the 🕒📍 button
 * opens time and place under the item. The place search is answered here in
 * the browser — the E2E server has no geocoder, and no test may reach one.
 */

import { test, expect } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import { signInPage } from './support/session';

test.use({ serviceWorkers: 'block' });

const { username: USER, password: PASS } = ACCOUNTS.dayCardUser;

test('a day card item gets a time and a place, which the planner then has', async ({ page }) => {
  await signInPage(page, USER, PASS);
  const trip = await page.request.post('/api/trips', {
    data: { name: 'E2E day card', planned_start_date: '2027-03-24', planned_end_date: '2027-03-25' },
  });
  expect(trip.ok()).toBeTruthy();
  const tripId = (await trip.json()).id as string;
  // The day planner shows once the trip holds something; a stay is enough.
  const stay = await page.request.post(`/api/trips/${tripId}/stays`, {
    data: {
      kind: 'hotel',
      place: { name: 'Houhaiyuan Hotel', address: 'No. 21 Liuyin Street, Beijing', lat: 39.9365, lon: 116.3839 },
      check_in_datetime: '2027-03-24T15:00',
      check_out_datetime: '2027-03-25T11:00',
    },
  });
  expect(stay.ok(), await stay.text()).toBeTruthy();
  // The day's city on the planner's route: the search should look there first.
  const stop = await page.request.post(`/api/trips/${tripId}/plan/stops`, {
    data: { name: 'Beijing', start_date: '2027-03-24', end_date: '2027-03-25', lat: 39.9057, lon: 116.3913 },
  });
  expect(stop.ok(), await stop.text()).toBeTruthy();
  // Ten suggestions, the one picked last: the list must scroll past the
  // card's edge rather than be cut off by it.
  const searches: URL[] = [];
  await page.route('**/api/places/search**', (route) => {
    searches.push(new URL(route.request().url()));
    const others = Array.from({ length: 9 }, (_, i) => ({
      name: `Temple ${i + 1}`, city: 'Beijing', address: '', lat: 39.9 + i / 100, lon: 116.4, countrycode: 'CN', category: 'poi',
    }));
    return route.fulfill({
      json: [...others, { name: 'Forbidden City', city: 'Beijing', address: '', lat: 39.9163, lon: 116.3972, countrycode: 'CN', category: 'poi' }],
    });
  });
  try {
    await page.goto(`/#/trips/${tripId}`);
    const card = page.locator('.dc-items').first();
    const add = card.locator('.dc-add');
    await add.fill('07:20 Muralha');
    await add.press('Enter');
    const muralha = card.locator('.dc-item').first();
    await expect(card.locator('.dc-time')).toHaveText('07:20');

    await muralha.getByTestId('item-details').click();
    const form = card.getByTestId('item-details-form');
    await form.locator('input[type="time"]').fill('08:30');
    await form.locator('input[type="text"]').fill('Forbidden');
    await page.getByRole('button', { name: /Forbidden City/ }).click();
    expect(searches.at(-1)?.searchParams.get('lat')).toBe('39.91');
    expect(searches.at(-1)?.searchParams.get('lon')).toBe('116.39');
    // Kept to the day's surroundings, not just ranked towards them.
    expect(searches.at(-1)?.searchParams.get('within_km')).toBe('150');
    // The card shows the change at once and saves it behind; wait for the save.
    const saved = page.waitForResponse((r) => r.request().method() === 'PATCH' && /\/plan\/items\//.test(r.url()));
    await form.getByRole('button', { name: /Salvar|Save/ }).click();
    expect((await saved).ok()).toBeTruthy();

    await expect(card.getByTestId('item-details-form')).toHaveCount(0);
    await expect(card.locator('.dc-time')).toHaveText('08:30');
    await expect(card.locator('.dc-place')).toHaveText('📍 Forbidden City');

    // Stored where the planner reads it.
    const plan = await (await page.request.get(`/api/trips/${tripId}/plan`)).json();
    const stored = plan.items.find((i: { title: string }) => i.title === 'Muralha');
    expect(stored).toMatchObject({ time: '08:30', place_name: 'Forbidden City', lat: 39.9163, lon: 116.3972 });
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
  }
});
