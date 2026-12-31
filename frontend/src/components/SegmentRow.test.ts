import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { render } from '@testing-library/svelte';
import SegmentRow from './SegmentRow.svelte';
import type { TripSegment } from '../api/types';

vi.mock('../lib/i18n', () => ({
  t: { subscribe: (fn: (value: (key: string, options?: { values?: Record<string, unknown> }) => string) => void) => {
    fn((key, options) => options?.values?.time ? `${key} ${options.values.time}` : key);
    return () => {};
  } },
}));

describe('SegmentRow dates', () => {
  beforeAll(() => { vi.stubEnv('TZ', 'UTC'); });
  afterAll(() => { vi.unstubAllEnvs(); });

  it('uses the departure place timezone for both date and clock', () => {
    const segment = {
      id: 's1', trip_id: 't1', type: 'train', operator: 'Rail', number: null,
      booking_reference: null, departure: { name: 'Chicago', timezone: 'America/Chicago' },
      departure_datetime: '2030-02-09T02:30:00Z',
      arrival: { name: 'Minneapolis', timezone: 'America/Chicago' }, arrival_datetime: '2030-02-09T04:00:00Z',
      duration_minutes: 90, seat: null, notes: null, created_by: null,
      created_by_username: null, created_at: '', updated_at: '',
    } as TripSegment;
    const { container } = render(SegmentRow, { props: { segment, onedit: vi.fn() } });
    expect(container.querySelector('.flight-row-date')?.textContent).toContain('8');
    expect(container.querySelector('.flight-row-dep')?.textContent).toBe('20:30');
  });
});
