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

/** Today in `zone` plus `offsetDays` calendar days (not 24-hour steps). */
function zoneDate(zone: string, offsetDays: number): string {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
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
    { title: 'Torre de Belém', date: today, time: '09:30' },
    { title: 'Sintra', date: tomorrow, time: '10:00' },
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
    await banner.click();
    await expect(page).toHaveURL(new RegExp(`#/trips/${tripId}/today`));

    const events = page.getByTestId('today-events').locator('li');
    await expect(events).toHaveText([/09:30\s*Torre de Belém/, /21:30\s*Fado/, /—\s*Comprar sardinhas/]);

    const stay = page.getByTestId('today-stay');
    await expect(stay).toContainText('Casa do Chiado');
    await expect(stay.getByTestId('map-google')).toHaveAttribute(
      'href',
      'https://www.google.com/maps/dir/?api=1&destination=38.7108,-9.1416',
    );
    await expect(page.locator('#today-tomorrow')).toBeVisible();
    await expect(page.locator('.today-list.compact')).toContainText('Sintra');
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
    // A fresh load: the trip page does not re-read when only the id in the
    // hash changes (a known gap, outside this spec).
    await page.goto('about:blank');
    await page.goto(`/#/trips/${pastId}`);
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
