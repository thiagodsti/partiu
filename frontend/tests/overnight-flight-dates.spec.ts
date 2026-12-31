import { test, expect } from '@playwright/test';
import { requireSeededServer } from './support/seed';
import { ACCOUNTS } from './support/accounts';

// The device/browser is in Paris while the flight crosses midnight between
// the airport time zones. Detail dates must follow each airport's local clock.
test.use({ timezoneId: 'Europe/Paris' });

async function signInAsOvernightUser(page: import('@playwright/test').Page): Promise<void> {
  const response = await page.request.post('/api/auth/login', {
    data: { username: ACCOUNTS.overnightUser.username, password: ACCOUNTS.overnightUser.password },
  });
  expect(response.ok()).toBe(true);
}

async function createTrip(page: import('@playwright/test').Page, name: string): Promise<string> {
  const response = await page.request.post('/api/trips', { data: { name } });
  expect(response.ok()).toBe(true);
  return (await response.json()).id as string;
}

async function addFlight(
  page: import('@playwright/test').Page,
  tripId: string,
  flightNumber: string,
  departureAirport: string,
  departureDatetime: string,
  arrivalAirport: string,
  arrivalDatetime: string,
): Promise<string> {
  const response = await page.request.post('/api/flights', {
    data: {
      flight_number: flightNumber,
      airline_name: 'Example Air',
      airline_code: flightNumber.slice(0, 2),
      departure_airport: departureAirport,
      departure_datetime: departureDatetime,
      arrival_airport: arrivalAirport,
      arrival_datetime: arrivalDatetime,
      trip_id: tripId,
    },
  });
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()).id as string;
}

test('flight detail displays each endpoint date and time in its airport timezone', async ({ page }) => {
  requireSeededServer();
  await signInAsOvernightUser(page);
  const tripId = await createTrip(page, 'E2E overnight timezone dates');
  try {
    const flightId = await addFlight(
      page,
      tripId,
      'PX101',
      'ORD',
      '2030-02-08T17:45',
      'CDG',
      '2030-02-09T09:05',
    );
    await page.goto(`/#/trips/${tripId}/flights/${flightId}`);

    const departure = page.locator('.flight-detail-airport').first();
    const arrival = page.locator('.flight-detail-airport').last();
    await expect(departure.locator('.airport-code')).toHaveText('ORD');
    await expect(departure.locator('.airport-time')).toHaveText('17:45');
    await expect(departure.locator('.airport-date').first()).toContainText('Fri');
    await expect(departure.locator('.airport-date').first()).toContainText('Feb 8, 2030');
    await expect(arrival.locator('.airport-code')).toHaveText('CDG');
    await expect(arrival.locator('.airport-time')).toHaveText('09:05');
    await expect(arrival.locator('.airport-date').first()).toContainText('Sat');
    await expect(arrival.locator('.airport-date').first()).toContainText('Feb 9, 2030');
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
  }
});

test('overnight flight covers its night in stay gaps while a later uncovered night remains visible', async ({ page }) => {
  requireSeededServer();
  await signInAsOvernightUser(page);
  const tripId = await createTrip(page, 'E2E overnight stay gap');
  try {
    await addFlight(page, tripId, 'PX201', 'ORD', '2030-02-08T17:45', 'CDG', '2030-02-09T09:05');
    await addFlight(page, tripId, 'QX202', 'CDG', '2030-02-10T10:00', 'LHR', '2030-02-10T11:20');

    const stayResponse = await page.request.post(`/api/trips/${tripId}/stays`, {
      data: {
        kind: 'hotel',
        place: { name: 'E2E Paris stay', lat: 48.8566, lon: 2.3522 },
        check_in_datetime: '2030-02-07T15:00',
        check_out_datetime: '2030-02-08T11:00',
      },
    });
    expect(stayResponse.status()).toBe(201);

    await page.goto(`/#/trips/${tripId}`);
    const gaps = page.locator('.stays-gap-dates');
    await expect(gaps).toBeVisible();
    await expect(gaps).toContainText('Feb 9, 2030');
    await expect(gaps).not.toContainText('Feb 8, 2030');
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
  }
});
