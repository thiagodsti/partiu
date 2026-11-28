import { describe, it, expect } from 'vitest';
import type { Flight, PlanItem, TripSegment, TripStay } from '../api/types';
import { dateKeyIn, eventsOn, mapLinks, nextEvent, untilParts, wallClockToInstant, zoneOfDay } from './today';

const stay = (over: Partial<TripStay> = {}): TripStay =>
  ({
    id: 'st1',
    trip_id: 't1',
    kind: 'hotel',
    place: { name: 'Casa', address: 'Rua das Flores 10, Lisboa', lat: 38.71, lon: -9.14, timezone: 'Europe/Lisbon', country_code: 'PT' },
    check_in_datetime: '2026-11-27T15:00:00+00:00',
    check_in_date: '2026-11-27',
    check_out_datetime: '2026-11-30T11:00:00+00:00',
    check_out_date: '2026-11-30',
    ...over,
  }) as TripStay;

const item = (id: string, date: string, time: string | null, title: string): PlanItem =>
  ({ id, date, time, title, notes: null, place_name: null, lat: null, lon: null, status: 'idea', sort_order: 0 }) as PlanItem;

const flight = (over: Partial<Flight>): Flight =>
  ({
    id: 'f1',
    flight_number: 'TP123',
    departure_airport: 'LIS',
    arrival_airport: 'OPO',
    departure_timezone: 'Europe/Lisbon',
    arrival_timezone: 'Europe/Lisbon',
    departure_terminal: '1',
    departure_gate: null,
    seat: '12A',
    status: null,
    ...over,
  }) as Flight;

describe('today', () => {
  it('reads a wall-clock time in the place\'s zone, not the device\'s', () => {
    // 20:00 in Beijing (UTC+8) is 12:00 UTC.
    expect(wallClockToInstant('2027-03-28', '20:00', 'Asia/Shanghai').toISOString()).toBe('2027-03-28T12:00:00.000Z');
    // Lisbon is on summer time (UTC+1) in May.
    expect(wallClockToInstant('2027-05-10', '09:30', 'Europe/Lisbon').toISOString()).toBe('2027-05-10T08:30:00.000Z');
  });

  it('dates an instant where it happens', () => {
    const late = new Date('2026-11-28T23:30:00Z');
    expect(dateKeyIn(late, 'Europe/Lisbon')).toBe('2026-11-28');
    expect(dateKeyIn(late, 'Asia/Shanghai')).toBe('2026-11-29');
  });

  it('a day is lived in the zone of its stay', () => {
    expect(zoneOfDay([stay()], '2026-11-28')).toBe('Europe/Lisbon');
    expect(zoneOfDay([stay()], '2026-11-30')).toBe('Europe/Lisbon'); // the checkout morning
    expect(zoneOfDay([stay()], '2026-12-05')).toBeNull();
  });

  it('lists the day in time order with untimed items last', () => {
    const events = eventsOn('2026-11-28', {
      tripId: 't1',
      flights: [flight({ departure_datetime: '2026-11-28T18:00:00Z', arrival_datetime: '2026-11-28T19:00:00Z' })],
      segments: [],
      stays: [stay()],
      rentals: [],
      items: [item('a', '2026-11-28', '21:30', 'Fado'), item('b', '2026-11-28', null, 'Buy pastéis'), item('c', '2026-11-28', '09:30', 'Belém')],
    });
    expect(events.map((e) => e.title)).toEqual(['Belém', '✈️ TP123 LIS → OPO', 'Fado', 'Buy pastéis']);
    expect(events[1].detail).toBe('T1 · Seat 12A');
    expect(events[1].href).toBe('#/trips/t1/flights/f1');
  });

  it('puts check-in and check-out on their days', () => {
    const data = { tripId: 't1', flights: [], segments: [], stays: [stay()], rentals: [], items: [] };
    expect(eventsOn('2026-11-27', data).map((e) => e.kind)).toEqual(['check_in']);
    expect(eventsOn('2026-11-30', data).map((e) => e.kind)).toEqual(['check_out']);
    expect(eventsOn('2026-11-28', data)).toEqual([]);
  });

  it('a train shows on the day it leaves, at its station\'s time', () => {
    const train = {
      id: 's1',
      type: 'train',
      operator: 'CP',
      number: 'AP 131',
      seat: null,
      departure: { name: 'Lisboa Oriente', timezone: 'Europe/Lisbon' },
      arrival: { name: 'Porto Campanhã', timezone: 'Europe/Lisbon' },
      departure_datetime: '2026-11-30T10:00:00Z',
      arrival_datetime: '2026-11-30T12:50:00Z',
    } as TripSegment;
    const [e] = eventsOn('2026-11-30', { tripId: 't1', flights: [], segments: [train], stays: [], rentals: [], items: [] });
    expect(e.title).toBe('🚆 Lisboa Oriente → Porto Campanhã');
    expect(e.time).toBe('10:00');
    expect(e.detail).toBe('CP · AP 131');
  });

  it('a cancelled flight is not on the day', () => {
    const events = eventsOn('2026-11-28', {
      tripId: 't1',
      flights: [flight({ status: 'cancelled', departure_datetime: '2026-11-28T18:00:00Z', arrival_datetime: '2026-11-28T19:00:00Z' })],
      segments: [],
      stays: [],
      rentals: [],
      items: [],
    });
    expect(events).toEqual([]);
  });

  it('next is the first timed thing still ahead, and the countdown counts to it', () => {
    const events = eventsOn('2026-11-28', {
      tripId: 't1',
      flights: [],
      segments: [],
      stays: [stay()],
      rentals: [],
      items: [item('a', '2026-11-28', '09:30', 'Belém'), item('b', '2026-11-28', '21:30', 'Fado'), item('c', '2026-11-28', null, 'Later')],
    });
    const now = new Date('2026-11-28T19:15:00Z'); // 19:15 in Lisbon (UTC+0 in November)
    const next = nextEvent(events, now);
    expect(next?.title).toBe('Fado');
    expect(untilParts(next!.at!, now)).toEqual({ h: 2, m: 15 });
    expect(nextEvent(events, new Date('2026-11-28T23:00:00Z'))).toBeUndefined();
  });

  it('directions outside China: Google, then Apple Maps, to the pin', () => {
    const links = mapLinks(stay());
    expect(links.map((l) => l.app)).toEqual(['google', 'apple']);
    expect(links[0].href).toBe('https://www.google.com/maps/dir/?api=1&destination=38.71,-9.14');
    expect(links[1].href).toBe('https://maps.apple.com/?daddr=38.71,-9.14&q=Casa');
  });

  it('without a pin, a search for the address', () => {
    const noPin = stay({ place: { ...stay().place, lat: null, lon: null } });
    expect(mapLinks(noPin)[0].href).toBe('https://www.google.com/maps/search/?api=1&query=Rua%20das%20Flores%2010%2C%20Lisboa');
  });

  it('in China, Amap first (told the pin is WGS-84) and no Google', () => {
    const chengdu = stay({
      place: {
        name: 'IntercityHotel',
        address: 'No. 1 Xiaotong Lane, Chengdu',
        local_address: '成都市青羊区小通巷1号',
        lat: 30.6702,
        lon: 104.0509,
        timezone: 'Asia/Shanghai',
        country_code: 'CN',
      },
    });
    const links = mapLinks(chengdu);
    expect(links.map((l) => l.app)).toEqual(['amap', 'apple']);
    expect(links[0].href).toBe('https://uri.amap.com/navigation?to=104.0509,30.6702,IntercityHotel&coordinate=wgs84&callnative=1');
    const noPin = stay({ place: { ...chengdu.place, lat: null, lon: null } });
    // The search uses the address a Chinese map can read.
    expect(mapLinks(noPin)[0].href).toContain(encodeURIComponent('成都市青羊区小通巷1号'));
  });
});
