import { describe, it, expect, vi, beforeEach } from 'vitest';

const { mockForecast } = vi.hoisted(() => ({ mockForecast: vi.fn() }));
vi.mock('../api/client', () => ({ weatherApi: { forecast: mockForecast } }));

import { dayPlaces, describeWeather, eventSpot, forecastFor, forgetForecasts, hourAt, spotKey, weatherSpot } from './weather';
import type { TodayEvent } from './today';
import type { PlanStop, TripStay } from '../api/types';

const stay = (inDate: string, outDate: string, lat: number | null, lon: number | null) =>
  ({
    id: `${inDate}`,
    check_in_date: inDate,
    check_out_date: outDate,
    place: { name: 'Hotel', lat, lon },
  }) as unknown as TripStay;
const stop = (start: string, end: string, lat: number | null, lon: number | null, name = 'City') =>
  ({ id: start, name, start_date: start, end_date: end, lat, lon }) as unknown as PlanStop;

describe('weatherSpot', () => {
  it("is the night's stay first", () => {
    const stays = [stay('2026-12-21', '2026-12-23', -27.6, -48.47), stay('2026-12-23', '2026-12-25', -27.7, -48.5)];
    expect(weatherSpot(stays, [], '2026-12-23')).toEqual({ lat: -27.7, lon: -48.5 });
  });

  it('is the stay checked out of on the last morning, then the city', () => {
    const stays = [stay('2026-12-21', '2026-12-23', -27.6, -48.47)];
    expect(weatherSpot(stays, [], '2026-12-23')).toEqual({ lat: -27.6, lon: -48.47 });
    expect(weatherSpot([], [stop('2026-12-21', '2026-12-24', 1, 2)], '2026-12-24')).toEqual({ lat: 1, lon: 2 });
  });

  it('skips places without a pin, and gives none rather than a wrong place', () => {
    const stays = [stay('2026-12-21', '2026-12-23', null, null)];
    expect(weatherSpot(stays, [stop('2026-12-21', '2026-12-23', 3, 4)], '2026-12-22')).toEqual({ lat: 3, lon: 4 });
    expect(weatherSpot(stays, [], '2026-12-22')).toBeNull();
  });
});

describe('dayPlaces', () => {
  // Wake up in Lisbon, sleep in Florianópolis.
  const lisbon = stay('2026-12-22', '2026-12-23', 38.79, -9.12);
  const floripa = stay('2026-12-23', '2027-01-15', -27.59, -48.51);
  const stops = [stop('2026-12-22', '2026-12-23', 38.72, -9.14, 'Lisboa'), stop('2026-12-23', '2027-01-15', -27.6, -48.55, 'Florianópolis')];

  it('on a travel day is the morning and the night, named by the city slept in', () => {
    expect(dayPlaces([lisbon, floripa], stops, '2026-12-23')).toEqual([
      { spot: { lat: 38.79, lon: -9.12 }, name: 'Lisboa' },
      { spot: { lat: -27.59, lon: -48.51 }, name: 'Florianópolis' },
    ]);
  });

  it('names a stay when the planner has no city', () => {
    expect(dayPlaces([lisbon, floripa], [], '2026-12-23').map((p) => p.name)).toEqual(['Hotel', 'Hotel']);
  });

  it('is one place on an ordinary day, and on a move across town', () => {
    expect(dayPlaces([lisbon, floripa], stops, '2026-12-24')).toEqual([{ spot: { lat: -27.59, lon: -48.51 }, name: '' }]);
    const acrossTown = stay('2026-12-23', '2026-12-26', 38.71, -9.14);
    expect(dayPlaces([lisbon, acrossTown], [], '2026-12-23')).toHaveLength(1);
  });

  it('is nothing when nothing is pinned', () => {
    expect(dayPlaces([stay('2026-12-22', '2026-12-24', null, null)], [], '2026-12-23')).toEqual([]);
  });
});

describe('eventSpot', () => {
  const ev = (over: Partial<TodayEvent>) => ({ key: 'k', kind: 'item', at: null, time: null, title: 't', ...over }) as TodayEvent;
  const day = { lat: 1, lon: 1 };

  it("is the event's own place, then its airport's", () => {
    expect(eventSpot(ev({ kind: 'check_out', point: { lat: 2, lon: 2 } }), {}, day)).toEqual({ lat: 2, lon: 2 });
    expect(eventSpot(ev({ kind: 'flight', airport: 'LIS' }), { LIS: { lat: 3, lon: 3 } }, day)).toEqual({ lat: 3, lon: 3 });
  });

  it("is the day's place only for a planner item without a pin", () => {
    expect(eventSpot(ev({ kind: 'item' }), {}, day)).toEqual(day);
    // An airport not looked up yet is not the day's place: it may be far away.
    expect(eventSpot(ev({ kind: 'flight', airport: 'FLN' }), {}, day)).toBeNull();
    expect(eventSpot(ev({ kind: 'check_in' }), {}, day)).toBeNull();
  });
});

describe('describeWeather', () => {
  it('reads the WMO codes', () => {
    expect(describeWeather(0)).toEqual({ icon: '☀️', key: 'clear' });
    expect(describeWeather(63).key).toBe('rain');
    expect(describeWeather(66).key).toBe('freezing_rain');
    expect(describeWeather(81).key).toBe('showers');
    expect(describeWeather(99).key).toBe('thunderstorm');
    expect(describeWeather(42).key).toBe('unknown');
  });
});

describe('forecastFor', () => {
  beforeEach(() => {
    forgetForecasts();
    mockForecast.mockReset();
  });
  const DAYS = [{ date: '2026-12-22', code: 1, max_c: 31, min_c: 21, rain_chance: 10 }];
  const HOURS = [{ at: '2026-12-22T13:00:00Z', code: 2, temp_c: 27, rain_chance: 0 }];
  const FULL = { days: DAYS, hours: HOURS };

  it('asks once per spot', async () => {
    mockForecast.mockResolvedValue({ available: true, ...FULL });
    expect(await forecastFor({ lat: -27.604, lon: -48.466 })).toEqual(FULL);
    expect(await forecastFor({ lat: -27.60401, lon: -48.46601 })).toEqual(FULL);
    expect(mockForecast).toHaveBeenCalledTimes(1);
    expect(spotKey({ lat: -27.604, lon: -48.466 })).toBe('-27.6040,-48.4660');
  });

  it('keeps two spots of one cell apart: near a border they are two zones', async () => {
    // Galicia and northern Portugal share the cell (42.0, -8.6).
    mockForecast.mockResolvedValue({ available: true, ...FULL });
    await forecastFor({ lat: 42.048, lon: -8.646 });
    await forecastFor({ lat: 42.02, lon: -8.63 });
    expect(mockForecast).toHaveBeenCalledTimes(2);
  });

  it('asks again after half an hour', async () => {
    mockForecast.mockResolvedValue({ available: true, ...FULL });
    await forecastFor({ lat: 1, lon: 1 }, 0);
    await forecastFor({ lat: 1, lon: 1 }, 31 * 60_000);
    expect(mockForecast).toHaveBeenCalledTimes(2);
  });

  it('does not keep a failure or an empty answer', async () => {
    mockForecast.mockRejectedValueOnce(new Error('offline'));
    expect(await forecastFor({ lat: 1, lon: 1 })).toEqual({ days: [], hours: [] });
    mockForecast.mockResolvedValueOnce({ available: true, days: [], hours: [] });
    expect((await forecastFor({ lat: 1, lon: 1 })).days).toEqual([]);
    mockForecast.mockResolvedValueOnce({ available: true, ...FULL });
    expect(await forecastFor({ lat: 1, lon: 1 })).toEqual(FULL);
    expect(mockForecast).toHaveBeenCalledTimes(3);
  });
});

describe('hourAt', () => {
  const hours = [
    { at: '2026-12-22T13:00:00Z', code: 2, temp_c: 27, rain_chance: 0 },
    { at: '2026-12-22T14:00:00Z', code: 61, temp_c: 24, rain_chance: 80 },
  ];

  it('reads the hour an instant falls in', () => {
    expect(hourAt(hours, new Date('2026-12-22T13:30:00Z'))?.temp_c).toBe(27);
    expect(hourAt(hours, new Date('2026-12-22T14:00:00Z'))?.temp_c).toBe(24);
  });

  it('is the same hour whatever zone the item was written in', () => {
    // 10:30 in Florianópolis and 14:30 in Lisbon are one instant.
    expect(hourAt(hours, new Date('2026-12-22T10:30:00-03:00'))?.temp_c).toBe(27);
    expect(hourAt(hours, new Date('2026-12-22T13:30:00+00:00'))?.temp_c).toBe(27);
  });

  it('gives nothing without a time or outside the forecast', () => {
    expect(hourAt(hours, null)).toBeUndefined();
    expect(hourAt(hours, new Date('2026-12-22T15:00:00Z'))).toBeUndefined();
  });
});
