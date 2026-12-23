import { describe, it, expect } from 'vitest';
import type { Flight, PlanItem, TripSegment, TripStay } from '../api/types';
import { addressLang, dateKeyIn, dayWalk, formatDuration, eventsOn, isCalendarDate, mapLinks, nextEvent, todayAt, tripDayOf, untilParts, wallClockToInstant, zoneOfDay } from './today';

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

  it('each event says where it happens, for the weather at its hour', () => {
    const lisbon = stay({ id: 'lx', check_in_date: '2026-12-22', check_out_date: '2026-12-23', check_out_datetime: '2026-12-23T12:00:00Z' });
    const floripa = stay({
      id: 'fl',
      place: { name: 'Casa', address: null, lat: -27.59, lon: -48.51, timezone: 'America/Sao_Paulo', country_code: 'BR' },
      check_in_date: '2026-12-23',
      check_in_datetime: '2026-12-23T22:00:00Z',
      check_out_date: '2027-01-15',
      check_out_datetime: '2027-01-15T14:00:00Z',
    });
    const pinned = { ...item('i1', '2026-12-23', '09:00', 'Belém'), lat: 38.69, lon: -9.21 } as PlanItem;
    const loose = item('i2', '2026-12-23', '10:00', 'Coffee');
    const events = eventsOn('2026-12-23', {
      tripId: 't1',
      flights: [flight({ departure_datetime: '2026-12-23T11:05:00Z', arrival_datetime: '2026-12-23T22:10:00Z', departure_airport: 'LIS', arrival_airport: 'FLN', departure_timezone: 'Europe/Lisbon', arrival_timezone: 'America/Sao_Paulo' })],
      segments: [],
      stays: [lisbon, floripa],
      rentals: [],
      items: [pinned, loose],
    });
    const by = Object.fromEntries(events.map((e) => [e.key, e]));
    expect(by['co-lx'].point).toEqual({ lat: 38.71, lon: -9.14 });
    expect(by['ci-fl'].point).toEqual({ lat: -27.59, lon: -48.51 });
    expect(by['f-f1'].airport).toBe('LIS');
    expect(by['i-i1'].point).toEqual({ lat: 38.69, lon: -9.21 });
    expect(by['i-i2'].point).toBeUndefined();
  });

  it('an overnight landing reads the arrival airport', () => {
    const [e] = eventsOn('2027-01-16', {
      tripId: 't1',
      flights: [flight({ departure_datetime: '2027-01-15T19:20:00Z', arrival_datetime: '2027-01-16T05:15:00Z', departure_airport: 'GRU', arrival_airport: 'LIS', departure_timezone: 'America/Sao_Paulo', arrival_timezone: 'Europe/Lisbon' })],
      segments: [],
      stays: [],
      rentals: [],
      items: [],
    });
    expect(e.airport).toBe('LIS');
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

  it('today is the date where the stay is, even when the device is a day behind', () => {
    const beijing = stay({
      place: { name: 'B', address: null, lat: null, lon: null, timezone: 'Asia/Shanghai', country_code: 'CN' },
      check_in_date: '2026-11-29',
      check_out_date: '2026-12-02',
    });
    // 23:00 UTC on the 28th is 07:00 on the 29th in Beijing, the first night.
    expect(todayAt([beijing], new Date('2026-11-28T23:00:00Z'))).toBe('2026-11-29');
    // The last instant of the 1st in Beijing, then the first of the 2nd (check-out).
    expect(todayAt([beijing], new Date('2026-12-01T15:59:59.999Z'))).toBe('2026-12-01');
    expect(todayAt([beijing], new Date('2026-12-01T16:00:00.000Z'))).toBe('2026-12-02');
  });

  it('a ?date has to be a real day', () => {
    expect(isCalendarDate('2026-11-29')).toBe(true);
    expect(isCalendarDate('2028-02-29')).toBe(true);
    expect(isCalendarDate('2026-02-30')).toBe(false);
    expect(isCalendarDate('2026-13-01')).toBe(false);
    expect(isCalendarDate('tomorrow')).toBe(false);
  });

  it('a flight the live status reports cancelled is not on the day either', () => {
    const events = eventsOn('2026-11-28', {
      tripId: 't1',
      flights: [flight({ live_status: 'cancelled', departure_datetime: '2026-11-28T18:00:00Z', arrival_datetime: '2026-11-28T19:00:00Z' })],
      segments: [],
      stays: [],
      rentals: [],
      items: [],
    });
    expect(events).toEqual([]);
  });

  it('gate and seat are labelled in the page\'s language', () => {
    const [e] = eventsOn('2026-11-28', {
      tripId: 't1',
      flights: [flight({ departure_gate: '12', departure_datetime: '2026-11-28T18:00:00Z', arrival_datetime: '2026-11-28T19:00:00Z' })],
      segments: [],
      stays: [],
      rentals: [],
      items: [],
      labels: { gate: 'Portão', seat: 'Assento' },
    });
    expect(e.detail).toBe('T1 · Portão 12 · Assento 12A');
  });

  it('next is the earliest ahead, whatever order the list is in', () => {
    const at = (iso: string) => ({ key: iso, kind: 'item' as const, at: new Date(iso), time: null, title: iso });
    const now = new Date('2026-11-28T10:00:00Z');
    expect(nextEvent([at('2026-11-28T20:00:00Z'), at('2026-11-28T12:00:00Z'), at('2026-11-28T09:00:00Z')], now)?.title).toBe(
      '2026-11-28T12:00:00Z',
    );
  });

  it('a local-script address is tagged with its language', () => {
    expect(addressLang('成都市青羊区小通巷1号', 'CN')).toBe('zh');
    expect(addressLang('東京都新宿区西新宿2-8-1', 'JP')).toBe('ja');
    expect(addressLang('とうきょう', null)).toBe('ja');
    expect(addressLang('서울특별시 중구', 'KR')).toBe('ko');
    expect(addressLang('臺北市信義區', 'TW')).toBe('zh-Hant');
    expect(addressLang('Rua Garrett 120', 'PT')).toBeUndefined();
  });

  it('a stay with no timezone shows the time that was typed, wherever the device is', () => {
    // Stored as given with a UTC tag, because nothing said where it was.
    const unzoned = stay({
      place: { name: 'Typed', address: null, lat: null, lon: null, timezone: null, country_code: null },
      check_in_datetime: '2026-11-27T15:00:00+00:00',
    });
    const [e] = eventsOn('2026-11-27', { tripId: 't1', flights: [], segments: [], stays: [unzoned], rentals: [], items: [] });
    expect(e.time).toBe('15:00');
  });
});

describe('dayWalk', () => {
  const pinned = (id: string, date: string, time: string | null, title: string, lat: number, lon: number): PlanItem =>
    ({ ...item(id, date, time, title), place_name: title, lat, lon }) as PlanItem;
  const day = (date: string, items: PlanItem[], stays: TripStay[]) =>
    dayWalk(date, eventsOn(date, { tripId: 't1', flights: [], segments: [], stays, rentals: [], items }), items, stays);

  it('goes from the hotel woken up in, through the pinned places in the day\'s order, to tonight\'s', () => {
    const items = [
      pinned('a', '2026-11-28', null, 'Chiado', 38.71, -9.14),
      pinned('b', '2026-11-28', '15:00', 'Belém', 38.69, -9.21),
      pinned('c', '2026-11-28', '09:00', 'Alfama', 38.71, -9.13),
      item('d', '2026-11-28', '12:00', 'Almoço'), // no pin: not on the map
      pinned('e', '2026-11-29', '10:00', 'Sintra', 38.8, -9.39), // another day
    ];
    const walk = day('2026-11-28', items, [stay()]);
    expect(walk.map((w) => [w.kind, w.title, w.number])).toEqual([
      ['stay', 'Casa', undefined],
      ['item', 'Alfama', 1],
      ['item', 'Belém', 2],
      ['item', 'Chiado', 3],
      ['stay', 'Casa', undefined],
    ]);
  });

  it('moves between hotels on a changeover day', () => {
    const second = stay({ id: 'st2', place: { ...stay().place, name: 'Porto Inn', lat: 41.15, lon: -8.61 }, check_in_date: '2026-11-30', check_out_date: '2026-12-02' });
    const walk = day('2026-11-30', [pinned('a', '2026-11-30', null, 'Ribeira', 41.14, -8.61)], [stay(), second]);
    expect(walk.map((w) => w.title)).toEqual(['Casa', 'Ribeira', 'Porto Inn']);
  });

  it('draws nothing for a day with no pinned place, and leaves out a hotel with no pin', () => {
    expect(day('2026-11-28', [item('a', '2026-11-28', null, 'Descansar')], [stay()])).toEqual([]);
    const unpinned = stay({ place: { ...stay().place, lat: null, lon: null } });
    expect(day('2026-11-28', [pinned('a', '2026-11-28', null, 'Alfama', 38.71, -9.13)], [unpinned]).map((w) => w.title)).toEqual(['Alfama']);
  });
});

describe('formatDuration', () => {
  it('reads as minutes, then hours and minutes', () => {
    expect(formatDuration(20)).toBe('1 min');
    expect(formatDuration(25 * 60)).toBe('25 min');
    expect(formatDuration(80 * 60)).toBe('1 h 20 min');
    expect(formatDuration(2 * 3600)).toBe('2 h');
  });
});

describe('tripDayOf', () => {
  const trip = { start_date: '2026-12-21', end_date: '2026-12-25' };

  it('numbers the days from one, the last day included', () => {
    expect(tripDayOf(trip, '2026-12-21')).toEqual({ n: 1, total: 5 });
    expect(tripDayOf(trip, '2026-12-25')).toEqual({ n: 5, total: 5 });
  });

  it('is null outside the trip or without both dates', () => {
    expect(tripDayOf(trip, '2026-12-20')).toBeNull();
    expect(tripDayOf(trip, '2026-12-26')).toBeNull();
    expect(tripDayOf({ start_date: '2026-12-21', end_date: null }, '2026-12-22')).toBeNull();
  });

  it('crosses a month and a daylight-saving change by calendar days', () => {
    expect(tripDayOf({ start_date: '2027-03-27', end_date: '2027-04-02' }, '2027-04-01')).toEqual({ n: 6, total: 7 });
  });
});
