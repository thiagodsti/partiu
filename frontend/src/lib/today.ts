/**
 * "Today" on a trip: what happens on one local day, in time order, and what
 * comes next.
 *
 * Everything here is pure and works from what the trip page already loads
 * (flights, ground legs, stays, car rentals and the planner's items), so the
 * Today screen needs no endpoint of its own.
 *
 * Times are the place's, never the device's: a phone still on São Paulo time
 * in Beijing must not show the 08:00 train as 21:00. Bookings carry their own
 * timezone; a planner item's "07:20" is wall-clock time where the traveller is
 * that day, so it is read in the zone of the night's stay (or the device's,
 * when nothing says otherwise).
 */
import type { Flight, PlanItem, TripCarRental, TripSegment, TripStay } from '../api/types';
import { isFlightCancelled } from './utils';

export type TodayKind = 'flight' | 'segment' | 'check_in' | 'check_out' | 'pickup' | 'dropoff' | 'item';

export interface TodayEvent {
  key: string;
  kind: TodayKind;
  /** The real instant, for ordering and the countdown; null for an item with
   * no time (it is listed after the timed ones). */
  at: Date | null;
  /** HH:MM at the place it happens. */
  time: string | null;
  title: string;
  /** A second line: route, seat, address. */
  detail?: string;
  href?: string;
  /** Where it happens, for the weather at its hour: the stay, the station,
   * the rental counter, the item's pin. */
  point?: { lat: number; lon: number };
  /** A flight's airport (departure, or arrival for a landing), whose position
   * the page looks up: a flight carries only the code. */
  airport?: string;
}

/** A pin, or nothing when either coordinate is missing. */
function pin(p: { lat?: number | null; lon?: number | null } | null | undefined): { lat: number; lon: number } | undefined {
  return p && p.lat != null && p.lon != null ? { lat: p.lat, lon: p.lon } : undefined;
}

const SEGMENT_ICON: Record<string, string> = { train: '🚆', bus: '🚌', ferry: '⛴️', car: '🚗' };

/** YYYY-MM-DD of `instant` in `tz` (the device's zone when null). */
export function dateKeyIn(instant: Date, tz?: string | null): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: tz || undefined,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(instant);
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

/** HH:MM of `instant` in `tz`. */
export function timeIn(instant: Date, tz?: string | null): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: tz || undefined,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(instant);
}

/** The instant a wall-clock `date`/`time` names in `tz`. */
export function wallClockToInstant(date: string, time: string, tz?: string | null): Date {
  const [y, mo, d] = date.split('-').map(Number);
  const [h, mi] = time.split(':').map(Number);
  const guess = Date.UTC(y, mo - 1, d, h, mi);
  if (!tz) return new Date(y, mo - 1, d, h, mi);
  // The zone's offset at that moment, read back through Intl; once more after
  // correcting, so a time near a DST change settles on the right side.
  let instant = guess;
  for (let i = 0; i < 2; i++) {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: tz,
      hourCycle: 'h23',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    }).formatToParts(new Date(instant));
    const get = (t: string) => Number(parts.find((p) => p.type === t)?.value);
    const shown = Date.UTC(get('year'), get('month') - 1, get('day'), get('hour'), get('minute'));
    instant += guess - shown;
  }
  return new Date(instant);
}

/** The stay whose night starts on `date` (check-in ≤ date < check-out). */
export function stayForNight(stays: TripStay[], date: string): TripStay | undefined {
  return stays.find((s) => s.check_in_date <= date && date < s.check_out_date);
}

/** The zone a day is lived in: the night's stay, else the morning's checkout,
 * else none (the device's). */
export function zoneOfDay(stays: TripStay[], date: string): string | null {
  const tonight = stayForNight(stays, date);
  if (tonight?.place.timezone) return tonight.place.timezone;
  const leaving = stays.find((s) => s.check_out_date === date);
  return leaving?.place.timezone ?? null;
}

/** Today where the traveller is. The device's date can be a day off (a phone
 * still on home time), so each stay's zone is asked for its own date there,
 * and the first stay whose night it is — or whose check-out morning — wins;
 * with none, the device's date. */
export function todayAt(stays: TripStay[], now: Date): string {
  for (const s of stays) {
    const tz = s.place.timezone;
    if (!tz) continue;
    const there = dateKeyIn(now, tz);
    if (s.check_in_date <= there && there < s.check_out_date) return there;
  }
  for (const s of stays) {
    const tz = s.place.timezone;
    if (!tz) continue;
    const there = dateKeyIn(now, tz);
    if (s.check_out_date === there) return there;
  }
  return dateKeyIn(now);
}

/** Which day of the trip `today` is ("Day 2 of 5"), or null outside it or
 * without both dates. Shared by the Today screen and the trips list's banner,
 * so the two never number the same day differently. */
export function tripDayOf(
  trip: { start_date?: string | null; end_date?: string | null },
  today: string,
): { n: number; total: number } | null {
  const start = trip.start_date?.slice(0, 10);
  const end = trip.end_date?.slice(0, 10);
  if (!start || !end || today < start || today > end) return null;
  const days = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000);
  return { n: days(start, today) + 1, total: days(start, end) + 1 };
}

/** A real YYYY-MM-DD calendar date (no 2026-02-30). */
export function isCalendarDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [y, m, d] = value.split('-').map(Number);
  const back = new Date(Date.UTC(y, m - 1, d));
  return back.getUTCFullYear() === y && back.getUTCMonth() === m - 1 && back.getUTCDate() === d;
}

/** Labels the page translates; English by default. */
export interface DayLabels {
  gate: string;
  seat: string;
}

/** The zone a booking's instants are read in. A place with no timezone (typed
 * by hand, no pin) was stored with its wall clock tagged UTC, so reading it in
 * UTC gives back the time that was entered; the device's zone would shift it. */
function bookingZone(tz: string | null | undefined): string {
  return tz || 'UTC';
}

interface DayData {
  tripId: string;
  flights: Flight[];
  segments: TripSegment[];
  stays: TripStay[];
  rentals: TripCarRental[];
  items: PlanItem[];
  labels?: DayLabels;
}

/** Everything that happens on `date`, timed things first in time order. */
export function eventsOn(date: string, data: DayData): TodayEvent[] {
  const out: TodayEvent[] = [];
  const zone = zoneOfDay(data.stays, date);
  const labels = data.labels ?? { gate: 'Gate', seat: 'Seat' };

  for (const f of data.flights) {
    if (isFlightCancelled(f) || !f.departure_datetime) continue;
    const dep = new Date(f.departure_datetime);
    const arr = f.arrival_datetime ? new Date(f.arrival_datetime) : null;
    if (dateKeyIn(dep, bookingZone(f.departure_timezone)) === date) {
      out.push({
        key: `f-${f.id}`,
        kind: 'flight',
        at: dep,
        time: timeIn(dep, bookingZone(f.departure_timezone)),
        title: `✈️ ${f.flight_number} ${f.departure_airport} → ${f.arrival_airport}`,
        detail: [f.departure_terminal && `T${f.departure_terminal}`, f.departure_gate && `${labels.gate} ${f.departure_gate}`, f.seat && `${labels.seat} ${f.seat}`]
          .filter(Boolean)
          .join(' · ') || undefined,
        href: `#/trips/${data.tripId}/flights/${f.id}`,
        airport: f.departure_airport,
      });
    } else if (arr && dateKeyIn(arr, bookingZone(f.arrival_timezone)) === date) {
      // An overnight flight lands today: the arrival is today's event.
      out.push({
        key: `fa-${f.id}`,
        kind: 'flight',
        at: arr,
        time: timeIn(arr, bookingZone(f.arrival_timezone)),
        title: `✈️ ${f.flight_number} → ${f.arrival_airport}`,
        href: `#/trips/${data.tripId}/flights/${f.id}`,
        airport: f.arrival_airport,
      });
    }
  }

  for (const s of data.segments) {
    const dep = new Date(s.departure_datetime);
    if (dateKeyIn(dep, bookingZone(s.departure.timezone)) !== date) continue;
    out.push({
      key: `s-${s.id}`,
      kind: 'segment',
      at: dep,
      time: timeIn(dep, bookingZone(s.departure.timezone)),
      title: `${SEGMENT_ICON[s.type] ?? '→'} ${s.departure.name} → ${s.arrival.name}`,
      detail: [s.operator, s.number, s.seat].filter(Boolean).join(' · ') || undefined,
      point: pin(s.departure),
    });
  }

  for (const st of data.stays) {
    if (st.check_in_date === date) {
      const at = new Date(st.check_in_datetime);
      out.push({ key: `ci-${st.id}`, kind: 'check_in', at, time: timeIn(at, bookingZone(st.place.timezone)), title: `🛏 ${st.place.name}`, detail: st.place.address ?? undefined, point: pin(st.place) });
    }
    if (st.check_out_date === date) {
      const at = new Date(st.check_out_datetime);
      out.push({ key: `co-${st.id}`, kind: 'check_out', at, time: timeIn(at, bookingZone(st.place.timezone)), title: `🧳 ${st.place.name}`, point: pin(st.place) });
    }
  }

  for (const r of data.rentals) {
    if (r.pickup_date === date) {
      const at = new Date(r.pickup_datetime);
      out.push({ key: `rp-${r.id}`, kind: 'pickup', at, time: timeIn(at, bookingZone(r.pickup.timezone)), title: `🚙 ${r.vendor}`, detail: r.pickup.name, point: pin(r.pickup) });
    }
    if (r.dropoff_date === date) {
      const at = new Date(r.dropoff_datetime);
      out.push({ key: `rd-${r.id}`, kind: 'dropoff', at, time: timeIn(at, bookingZone(r.dropoff.timezone)), title: `🚙 ${r.vendor}`, detail: r.dropoff.name, point: pin(r.dropoff) });
    }
  }

  for (const it of data.items) {
    if (it.date !== date) continue;
    out.push({
      key: `i-${it.id}`,
      kind: 'item',
      at: it.time ? wallClockToInstant(date, it.time, zone) : null,
      time: it.time,
      title: it.title,
      // The place only when it says something the title does not.
      detail: it.place_name && it.place_name !== it.title ? it.place_name : undefined,
      point: pin(it),
    });
  }

  return out.sort((a, b) => {
    if (a.at && b.at) return a.at.getTime() - b.at.getTime();
    if (a.at) return -1;
    if (b.at) return 1;
    return 0;
  });
}

/** One stop on the day's map. */
export interface DayStop {
  key: string;
  kind: 'stay' | 'item';
  title: string;
  lat: number;
  lon: number;
  /** 1-based, in the day's order; stays have none (they are the 🏨). */
  number?: number;
  /** The plan item's instant, for dimming what is behind. */
  at: Date | null;
}

/**
 * The day as a walk: the hotel woken up in, the day's places in the order the
 * list shows them (timed ones by time, then the rest in planner order), and
 * the hotel slept in. Only what has a pin is on it; a day with no pinned place
 * has no walk at all (a lone hotel is not a map worth drawing).
 *
 * The path is the order, not a route: the page draws it as straight dashed
 * lines and says so, since there is no routing service to ask.
 */
export function dayWalk(date: string, events: TodayEvent[], items: PlanItem[], stays: TripStay[]): DayStop[] {
  const byId = new Map(items.map((it) => [`i-${it.id}`, it]));
  const places: DayStop[] = [];
  for (const e of events) {
    const it = byId.get(e.key);
    if (!it || it.lat == null || it.lon == null) continue;
    places.push({ key: e.key, kind: 'item', title: it.title, lat: it.lat, lon: it.lon, number: places.length + 1, at: e.at });
  }
  if (places.length === 0) return [];
  const asStop = (s: TripStay | undefined, key: string): DayStop[] =>
    s && s.place.lat != null && s.place.lon != null
      ? [{ key, kind: 'stay', title: s.place.name, lat: s.place.lat, lon: s.place.lon, at: null }]
      : [];
  const [y, m, d] = date.split('-').map(Number);
  const yesterday = new Date(Date.UTC(y, m - 1, d - 1)).toISOString().slice(0, 10);
  return [
    ...asStop(stayForNight(stays, yesterday), 'morning'),
    ...places,
    ...asStop(stayForNight(stays, date), 'night'),
  ];
}

/** "25 min", "1 h 20 min": a leg's travel time. */
export function formatDuration(seconds: number): string {
  const minutes = Math.max(1, Math.round(seconds / 60));
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/** The earliest timed event still ahead of `now`, whatever order the list is
 * in (today's and tomorrow's lists are each sorted, but an overnight flight's
 * arrival can sort before a departure that comes first). */
export function nextEvent(events: TodayEvent[], now: Date): TodayEvent | undefined {
  let next: TodayEvent | undefined;
  for (const e of events) {
    if (!e.at || e.at.getTime() <= now.getTime()) continue;
    if (!next || e.at.getTime() < next.at!.getTime()) next = e;
  }
  return next;
}

/** "in 2 h 15 min" style, as hours and minutes. */
export function untilParts(at: Date, now: Date): { h: number; m: number } {
  const minutes = Math.max(0, Math.round((at.getTime() - now.getTime()) / 60000));
  return { h: Math.floor(minutes / 60), m: minutes % 60 };
}

export type MapApp = 'google' | 'apple' | 'amap';

/** Where a stay is in China, where Google Maps does not load without a VPN. */
export function inMainlandChina(stay: TripStay): boolean {
  const { country_code, timezone } = stay.place;
  return country_code === 'CN' || timezone === 'Asia/Shanghai' || timezone === 'Asia/Urumqi';
}

/** Directions to a stay, the first one being the one to offer first: Amap
 * (高德) and Apple Maps in China, Google and Apple Maps elsewhere. To its pin
 * when it has one (Amap is told the coordinates are WGS-84, or it shifts them
 * by its own GCJ-02 offset, about half a kilometre), else a search for its
 * address. Opened only when tapped. */
export function mapLinks(stay: TripStay): { app: MapApp; href: string }[] {
  const { lat, lon, address, local_address, name } = stay.place;
  const china = inMainlandChina(stay);
  const query = (china && local_address) || address || name;
  const pin = lat != null && lon != null;
  const google = pin
    ? `https://www.google.com/maps/dir/?api=1&destination=${lat},${lon}`
    : `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`;
  const apple = pin
    ? `https://maps.apple.com/?daddr=${lat},${lon}&q=${encodeURIComponent(name)}`
    : `https://maps.apple.com/?q=${encodeURIComponent(query)}`;
  const amap = pin
    ? `https://uri.amap.com/navigation?to=${lon},${lat},${encodeURIComponent(name)}&coordinate=wgs84&callnative=1`
    : `https://uri.amap.com/search?keyword=${encodeURIComponent(query)}&callnative=1`;
  return china
    ? [
        { app: 'amap', href: amap },
        { app: 'apple', href: apple },
      ]
    : [
        { app: 'google', href: google },
        { app: 'apple', href: apple },
      ];
}

/** The language of a local-script address, for `lang`: kana is Japanese and
 * hangul Korean whatever else is there; Han alone follows the country (Japan's
 * addresses can be all kanji), defaulting to Chinese. Undefined when unsure. */
export function addressLang(text: string | null | undefined, country?: string | null): string | undefined {
  if (!text) return undefined;
  if (/[\u3040-\u30ff]/.test(text)) return 'ja';
  if (/[\uac00-\ud7af\u1100-\u11ff]/.test(text)) return 'ko';
  if (/[\u4e00-\u9fff]/.test(text)) {
    if (country === 'JP') return 'ja';
    if (country === 'TW' || country === 'HK' || country === 'MO') return 'zh-Hant';
    return 'zh';
  }
  return undefined;
}
