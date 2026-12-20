/**
 * E2E test for the route proposed from the bookings (planner/route_suggestion.py).
 *
 * What matters end to end: a trip with flights and an empty route is offered
 * the cities between the flights; "Not now" hides the offer, across a reload,
 * yet "Suggest a route" brings it back; and accepting creates the stops.
 */

import { test, expect } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import { signInPage } from './support/session';

const USER = ACCOUNTS.planOwner.username;
const PASS = ACCOUNTS.planOwner.password;

function leg(tripId: string, number: string, dep: string, depAt: string, arr: string, arrAt: string) {
  return {
    flight_number: number,
    airline_code: 'TP',
    airline_name: 'TAP',
    departure_airport: dep,
    departure_datetime: depAt,
    arrival_airport: arr,
    arrival_datetime: arrAt,
    booking_reference: 'E2EROT',
    passenger_name: '',
    seat: '',
    cabin_class: '',
    departure_terminal: '',
    departure_gate: '',
    arrival_terminal: '',
    arrival_gate: '',
    notes: '',
    trip_id: tripId,
  };
}

test('the route is proposed from the flights, put off and accepted', async ({ page }) => {
  await signInPage(page, USER, PASS);
  const created = await page.request.post('/api/trips', {
    data: { name: 'E2E route suggestion', start_date: '2030-05-01', end_date: '2030-05-10' },
  });
  expect(created.ok()).toBeTruthy();
  const tripId = (await created.json()).id as string;

  try {
    // Stockholm → Lisbon (3 nights) → Florianópolis (6 nights) → home.
    for (const body of [
      leg(tripId, 'TP781', 'ARN', '2030-05-01T10:00', 'LIS', '2030-05-01T13:00'),
      leg(tripId, 'TP109', 'LIS', '2030-05-04T11:00', 'FLN', '2030-05-04T19:00'),
      leg(tripId, 'TP110', 'FLN', '2030-05-10T20:00', 'ARN', '2030-05-11T16:00'),
    ]) {
      expect((await page.request.post('/api/flights', { data: body })).status()).toBe(201);
    }

    await page.goto(`/#/trips/${tripId}/plan`);
    const offer = page.getByTestId('route-suggestion');
    await expect(offer).toBeVisible({ timeout: 15000 });
    await expect(offer.locator('.stop-chip')).toHaveCount(2);
    await expect(offer.locator('.stop-chip').nth(0)).toContainText('Lisbon');
    await expect(offer.locator('.stop-chip').nth(1)).toContainText('Florianópolis');

    // "Not now" hides it, also after a reload, and leaves a way back.
    await page.getByTestId('route-suggestion-dismiss').click();
    await expect(offer).toBeHidden();
    await page.reload();
    await expect(page.locator('.board')).toBeVisible({ timeout: 15000 });
    const restore = page.getByTestId('route-suggestion-restore');
    await expect(restore).toBeVisible();
    await expect(offer).toBeHidden();

    await restore.click();
    await expect(offer).toBeVisible();
    await expect(restore).toBeHidden();

    // Nothing was written until now; accepting creates the two stops.
    let plan = await (await page.request.get(`/api/trips/${tripId}/plan`)).json();
    expect(plan.stops).toHaveLength(0);
    await page.getByTestId('route-suggestion-accept').click();
    await expect(offer).toBeHidden();
    await expect(page.locator('.stop-chip', { hasText: 'Florianópolis' })).toBeVisible();

    plan = await (await page.request.get(`/api/trips/${tripId}/plan`)).json();
    expect(
      plan.stops.map((s: { name: string; start_date: string; end_date: string }) => [
        s.name,
        s.start_date,
        s.end_date,
      ]),
    ).toEqual([
      ['Lisbon', '2030-05-01', '2030-05-04'],
      ['Florianópolis', '2030-05-04', '2030-05-10'],
    ]);
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
  }
});
