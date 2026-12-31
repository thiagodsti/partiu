import { afterAll, beforeAll, describe, it, expect, vi } from 'vitest';
import { render } from '@testing-library/svelte';
import FlightRow from './FlightRow.svelte';
import type { Flight } from '../api/types';

vi.mock('../lib/i18n', () => ({
  t: { subscribe: (fn: (value: (key: string, options?: { values?: Record<string, unknown> }) => string) => void) => {
    fn((key, options) => options?.values?.time ? `${key} ${options.values.time}` : key);
    return () => {};
  } },
}));

describe('FlightRow dates', () => {
  beforeAll(() => { vi.stubEnv('TZ', 'UTC'); });
  afterAll(() => { vi.unstubAllEnvs(); });

  it('shows departure date and time in the departure airport timezone', () => {
    const flight = {
      id: 'f1', trip_id: 't1', flight_number: 'PX123',
      departure_airport: 'ORD', arrival_airport: 'CDG',
      departure_datetime: '2030-02-09T02:30:00Z', arrival_datetime: '2030-02-09T10:45:00Z',
      departure_timezone: 'America/Chicago', arrival_timezone: 'Europe/Paris',
      duration_minutes: 495, status: 'upcoming',
    } as Flight;
    const { container } = render(FlightRow, { props: { flight } });
    expect(container.querySelector('.flight-row-date')?.textContent).toContain('8');
    expect(container.querySelector('.flight-row-dep')?.textContent).toBe('20:30');
  });
});
