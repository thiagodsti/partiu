/** Upload the anonymized Italian easyJet booking fixture through the real API. */

import process from 'node:process';
import { readFile } from 'node:fs/promises';
import { expect, request, test, type APIRequestContext } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';

const BASE = process.env.E2E_BASE_URL ?? 'http://localhost:8000';
const USER = ACCOUNTS.easyjetUser;
const BOOKING_REF = 'TESTXYZ';

async function login(): Promise<APIRequestContext> {
  const ctx = await request.newContext({ baseURL: BASE });
  const res = await ctx.post('/api/auth/login', {
    data: { username: USER.username, password: USER.password },
  });
  expect(res.ok(), `sign in as ${USER.username}: ${await res.text()}`).toBeTruthy();
  return ctx;
}

test('uploading Italian and forwarded English easyJet confirmations imports both itineraries', async () => {
  const ctx = await login();
  const fixtures = [
    {
      name: 'easyjet.eml',
      path: '../../backend/tests/fixtures/easyjet_anonymized.eml',
      label: 'Italian easyJet confirmation',
    },
    {
      name: 'easyjet-en-forwarded.eml',
      path: '../../backend/tests/fixtures/easyjet_en_forwarded_anonymized.eml',
      label: 'forwarded English easyJet confirmation',
    },
  ];
  for (const item of fixtures) {
    const fixture = await readFile(new URL(item.path, import.meta.url));
    const res = await ctx.post('/api/sync/upload-eml', {
      multipart: {
        files: { name: item.name, mimeType: 'message/rfc822', buffer: fixture },
      },
    });
    expect(res.ok(), `upload ${item.label}: ${await res.text()}`).toBeTruthy();
    expect((await res.json()).flights_created, item.label).toBe(2);
  }

  const flightsRes = await ctx.get('/api/flights?limit=100');
  expect(flightsRes.ok()).toBeTruthy();
  const flights = (await flightsRes.json()).flights as {
    flight_number: string;
    departure_airport: string;
    arrival_airport: string;
    booking_reference: string | null;
    passenger_name: string | null;
  }[];
  expect(flights).toHaveLength(4);
  const outbound = flights.find((flight) => flight.flight_number === 'EC9101');
  const inbound = flights.find((flight) => flight.flight_number === 'EC9102');
  expect(outbound).toBeDefined();
  expect(inbound).toBeDefined();
  expect(outbound).toMatchObject({
    departure_airport: 'MXP',
    arrival_airport: 'LIS',
    booking_reference: BOOKING_REF,
    passenger_name: 'Test Passenger',
  });
  expect(inbound).toMatchObject({ departure_airport: 'LIS', arrival_airport: 'MXP' });

  const forwardedOutbound = flights.find((flight) => flight.flight_number === 'EC9201');
  const forwardedInbound = flights.find((flight) => flight.flight_number === 'EC9202');
  expect(forwardedOutbound).toMatchObject({
    departure_airport: 'LIS',
    arrival_airport: 'MAD',
    booking_reference: 'TESTABC',
    passenger_name: 'Test Passenger',
  });
  expect(forwardedInbound).toMatchObject({ departure_airport: 'MAD', arrival_airport: 'LIS' });
  await ctx.dispose();
});
