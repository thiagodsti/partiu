/**
 * E2E for the Today screen (#/trips/:id/today).
 *
 * A trip is built around the real today, in Lisbon's zone (the stay's), through
 * the API: a stay with a pin, a timed and an untimed plan item today, and one
 * tomorrow. What only a browser can check: the banner on the trips list, the
 * day's events in order with the untimed one last, tonight's stay with its
 * directions link, and tomorrow's glance.
 */

import { test, expect, type Page } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import { signInPage } from './support/session';

test.use({ serviceWorkers: 'block' });

const { username: USER, password: PASS } = ACCOUNTS.todayUser;
const ZONE = 'Europe/Lisbon';

/** The date in `zone` of `from` (now by default) plus `offsetDays` calendar
 * days (not 24-hour steps). */
function zoneDate(zone: string, offsetDays: number, from = new Date()): string {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(from);
  const [y, m, d] = today.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + offsetDays)).toISOString().slice(0, 10);
}
const lisbonDate = (offsetDays: number) => zoneDate(ZONE, offsetDays);

async function tripAroundToday(page: Page): Promise<string> {
  const [yesterday, today, tomorrow, after] = [-1, 0, 1, 2].map(lisbonDate);
  const trip = await page.request.post('/api/trips', {
    data: { name: 'E2E today', planned_start_date: yesterday, planned_end_date: after },
  });
  expect(trip.ok()).toBeTruthy();
  const tripId = (await trip.json()).id as string;
  const stay = await page.request.post(`/api/trips/${tripId}/stays`, {
    data: {
      kind: 'hotel',
      place: { name: 'Casa do Chiado', address: 'Rua Garrett 120, Lisboa', lat: 38.7108, lon: -9.1416 },
      check_in_datetime: `${yesterday}T15:00`,
      check_out_datetime: `${after}T11:00`,
    },
  });
  expect(stay.ok(), await stay.text()).toBeTruthy();
  for (const data of [
    { title: 'Comprar sardinhas', date: today },
    { title: 'Fado', date: today, time: '21:30' },
    { title: 'Torre de Belém', date: today, time: '09:30', place_name: 'Torre de Belém', lat: 38.6916, lon: -9.2160 },
    { title: 'Sintra', date: tomorrow, time: '10:00', place_name: 'Palácio da Pena', lat: 38.7876, lon: -9.3906 },
  ]) {
    expect((await page.request.post(`/api/trips/${tripId}/plan/items`, { data })).ok()).toBeTruthy();
  }
  return tripId;
}

test('an ongoing trip opens on its day, with tonight\'s stay and tomorrow', async ({ page }) => {
  await signInPage(page, USER, PASS);
  const tripId = await tripAroundToday(page);
  try {
    await page.goto('/#/');
    const banner = page.getByTestId('today-banner').filter({ hasText: 'E2E today' });
    await expect(banner).toBeVisible({ timeout: 15000 });
    // Yesterday to the day after tomorrow, in the stay's zone: today is day 2.
    await expect(banner.getByTestId('today-banner-day')).toHaveText(/(Day 2 of 4|Dia 2 de 4)/);
    await banner.click();
    await expect(page).toHaveURL(new RegExp(`#/trips/${tripId}/today`));

    const events = page.getByTestId('today-events').locator('li');
    await expect(events).toHaveText([/09:30\s*1\s*Torre de Belém/, /21:30\s*Fado/, /—\s*Comprar sardinhas/]);

    // The day's map: the one pinned place, numbered in the list and on the
    // map, between the hotel woken up in and the one slept in (the same here).
    const map = page.getByTestId('today-map');
    await expect(map).toBeVisible();
    await expect(events.nth(0).locator('.today-pin')).toHaveText('1');
    await expect(map.locator('.plan-pin.item')).toHaveText('1');
    await expect(map.locator('.plan-pin.stay')).toHaveCount(2);

    const stay = page.getByTestId('today-stay');
    await expect(stay).toContainText('Casa do Chiado');
    await expect(stay.getByTestId('map-google')).toHaveAttribute(
      'href',
      'https://www.google.com/maps/dir/?api=1&destination=38.7108,-9.1416',
    );
    await expect(page.locator('#today-tomorrow')).toBeVisible();
    await expect(page.locator('.today-list.compact')).toContainText('Sintra');
    // Tomorrow has its own map, and with no router the lines are straight.
    await expect(page.getByTestId('tomorrow-map').locator('.plan-pin.item')).toHaveText('1');
    await expect(page.getByTestId('day-map-legs')).toHaveCount(0);
    // And with no forecast service (WEATHER_URL is emptied), no weather.
    await expect(page.getByTestId('today-weather')).toHaveCount(0);
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
  }
});

test('the trip page offers Today only while the trip is on, and Today follows the id', async ({ page }) => {
  await signInPage(page, USER, PASS);
  const tripId = await tripAroundToday(page);
  const past = await page.request.post('/api/trips', {
    data: { name: 'E2E past', planned_start_date: '2020-01-01', planned_end_date: '2020-01-05' },
  });
  const pastId = (await past.json()).id as string;
  try {
    await page.goto(`/#/trips/${tripId}`);
    await expect(page.getByTestId('open-today')).toBeVisible({ timeout: 15000 });
    // Only the id in the hash changes: the trip page reads the new trip.
    await page.evaluate((id) => (location.hash = `#/trips/${id}`), pastId);
    await expect(page.getByRole('heading', { name: 'E2E past' })).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId('open-today')).toHaveCount(0);

    // Today itself does re-read when only the trip id in the hash changes.
    await page.goto(`/#/trips/${tripId}/today`);
    await expect(page.locator('.today-trip')).toHaveText('E2E today', { timeout: 15000 });
    await page.getByTestId('show-driver').click();
    await expect(page.getByTestId('driver-card')).toBeVisible();
    await page.evaluate((id) => (location.hash = `#/trips/${id}/today`), pastId);
    await expect(page.locator('.today-trip')).toHaveText('E2E past', { timeout: 15000 });
    await expect(page.getByTestId('driver-card')).toHaveCount(0);
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
    await page.request.delete(`/api/trips/${pastId}`);
  }
});

test('in China the stay reads in Chinese, opens big for the driver, and maps with Amap', async ({ page }) => {
  await signInPage(page, USER, PASS);
  const day = (o: number) => zoneDate('Asia/Shanghai', o);
  const trip = await page.request.post('/api/trips', {
    data: { name: 'E2E Chengdu', planned_start_date: day(-1), planned_end_date: day(2) },
  });
  const tripId = (await trip.json()).id as string;
  const stay = await page.request.post(`/api/trips/${tripId}/stays`, {
    data: {
      kind: 'hotel',
      place: {
        name: 'IntercityHotel Chengdu',
        address: 'No. 1 Xiaotong Lane, Chengdu',
        local_address: '成都市青羊区小通巷1号',
        lat: 30.6702,
        lon: 104.0509,
        country_code: 'CN',
      },
      check_in_datetime: `${day(-1)}T14:00`,
      check_out_datetime: `${day(2)}T12:00`,
    },
  });
  expect(stay.ok(), await stay.text()).toBeTruthy();
  try {
    await page.goto(`/#/trips/${tripId}/today`);
    await expect(page.getByTestId('today-local-address')).toHaveText('成都市青羊区小通巷1号', { timeout: 15000 });
    await expect(page.getByTestId('map-google')).toHaveCount(0);
    await expect(page.getByTestId('map-amap')).toHaveAttribute('href', /uri\.amap\.com\/navigation\?to=104\.0509,30\.6702/);

    await page.getByTestId('show-driver').click();
    const card = page.getByTestId('driver-card');
    await expect(card).toContainText('成都市青羊区小通巷1号');
    await expect(card).toContainText('IntercityHotel Chengdu');
    await card.click();
    await expect(card).toHaveCount(0);
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
  }
});

test('with a router, the day\'s map follows the streets and gives each leg a time', async ({ page }) => {
  await signInPage(page, USER, PASS);
  const tripId = await tripAroundToday(page);
  // The E2E server has no router (ROUTING_URL is emptied by the runner), so the
  // page is told it has one and the directions are answered here: no test may
  // reach a real routing service.
  await page.route('**/api/auth/me', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), routing: true } });
  });
  const asked: unknown[] = [];
  await page.route('**/api/directions', async (route) => {
    const body = route.request().postDataJSON() as { points: { lat: number; lon: number }[] };
    asked.push(body);
    const legs = body.points.slice(1).map((p, i) =>
      i === 0
        ? { mode: 'drive', coords: [[body.points[0].lat, body.points[0].lon], [38.70, -9.18], [p.lat, p.lon]], distance_m: 8200, duration_s: 1500 }
        : null,
    );
    await route.fulfill({ json: { available: true, legs } });
  });
  try {
    await page.goto(`/#/trips/${tripId}/today?date=${lisbonDate(0)}`);
    const legs = page.getByTestId('today-map').getByTestId('day-map-legs').locator('li');
    // Hotel → Belém by taxi, Belém → hotel with no way found.
    await expect(legs).toHaveCount(2);
    await expect(legs.nth(0)).toContainText('🚕 25 min');
    await expect(legs.nth(0)).toContainText('8.2 km');
    await expect(legs.nth(1)).toContainText(/no way|sem caminho/);
    expect(asked.length).toBeGreaterThan(0);
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
  }
});

test('with a forecast service, today and tomorrow show their weather', async ({ page }) => {
  await signInPage(page, USER, PASS);
  const tripId = await tripAroundToday(page);
  // The E2E server has no forecast service (WEATHER_URL is emptied by the
  // runner): the page is told it has one and the forecast is answered here.
  await page.route('**/api/auth/me', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), weather: true } });
  });
  const asked: string[] = [];
  await page.route('**/api/weather?**', async (route) => {
    asked.push(route.request().url());
    await route.fulfill({
      json: {
        available: true,
        days: [
          { date: lisbonDate(0), code: 1, max_c: 18, min_c: 11, rain_chance: 0 },
          { date: lisbonDate(1), code: 61, max_c: 15, min_c: 10, rain_chance: 80 },
        ],
        // Every hour of the three days, as instants; each carries its Lisbon
        // day's weather, so the check holds on either side of a DST change.
        hours: Array.from({ length: 96 }, (_, i) => {
          const at = new Date(Date.parse(`${lisbonDate(-1)}T00:00:00Z`) + i * 3_600_000);
          const day = zoneDate(ZONE, 0, at);
          return day === lisbonDate(1)
            ? { at: at.toISOString(), code: 61, temp_c: 13, rain_chance: 70 }
            : { at: at.toISOString(), code: 2, temp_c: 14, rain_chance: 0 };
        }),
      },
    });
  });
  try {
    await page.goto(`/#/trips/${tripId}/today?date=${lisbonDate(0)}`);
    const today = page.getByTestId('today-weather');
    await expect(today).toContainText('18° / 11°');
    await expect(today).toContainText('🌤️');
    await expect(today).not.toContainText('💧');
    const tomorrow = page.getByTestId('tomorrow-weather');
    await expect(tomorrow).toContainText('15° / 10°');
    await expect(tomorrow).toContainText('💧 80%');
    // Each timed plan item carries its hour's weather (Belém 09:30, Fado
    // 21:30, Sintra tomorrow at 10:00); the untimed one has none.
    const events = page.getByTestId('today-events').locator('li');
    await expect(events.nth(0).getByTestId('hour-weather')).toHaveText(/⛅\s*14°/);
    await expect(events.nth(1).getByTestId('hour-weather')).toHaveText(/⛅\s*14°/);
    await expect(events.nth(2).getByTestId('hour-weather')).toHaveCount(0);
    await expect(page.locator('.today-list.compact li').filter({ hasText: 'Sintra' }).getByTestId('hour-weather')).toHaveText(
      /🌧️\s*13°\s*💧70%/,
    );
    // The days are read at the hotel; a pinned item at its own place (Belém,
    // Sintra) — one request per ~11 km cell, never two for one.
    const cellOf = (u: string) => {
      const q = new URL(u).searchParams;
      return `${Number(q.get('lat')).toFixed(1)},${Number(q.get('lon')).toFixed(1)}`;
    };
    expect(asked.some((u) => u.includes('lat=38.7108') && u.includes('lon=-9.1416'))).toBe(true);
    expect(new Set(asked.map(cellOf)).size).toBe(asked.length);
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
  }
});
