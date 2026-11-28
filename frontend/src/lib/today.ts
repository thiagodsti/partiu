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

interface DayData {
  tripId: string;
  flights: Flight[];
  segments: TripSegment[];
  stays: TripStay[];
  rentals: TripCarRental[];
  items: PlanItem[];
}

/** Everything that happens on `date`, timed things first in time order. */
export function eventsOn(date: string, data: DayData): TodayEvent[] {
  const out: TodayEvent[] = [];
  const zone = zoneOfDay(data.stays, date);

  for (const f of data.flights) {
    if (f.status === 'cancelled' || !f.departure_datetime) continue;
    const dep = new Date(f.departure_datetime);
    const arr = f.arrival_datetime ? new Date(f.arrival_datetime) : null;
    if (dateKeyIn(dep, f.departure_timezone) === date) {
      out.push({
        key: `f-${f.id}`,
        kind: 'flight',
        at: dep,
        time: timeIn(dep, f.departure_timezone),
        title: `✈️ ${f.flight_number} ${f.departure_airport} → ${f.arrival_airport}`,
        detail: [f.departure_terminal && `T${f.departure_terminal}`, f.departure_gate && `Gate ${f.departure_gate}`, f.seat && `Seat ${f.seat}`]
          .filter(Boolean)
          .join(' · ') || undefined,
        href: `#/trips/${data.tripId}/flights/${f.id}`,
      });
    } else if (arr && dateKeyIn(arr, f.arrival_timezone) === date) {
      // An overnight flight lands today: the arrival is today's event.
      out.push({
        key: `fa-${f.id}`,
        kind: 'flight',
        at: arr,
        time: timeIn(arr, f.arrival_timezone),
        title: `✈️ ${f.flight_number} → ${f.arrival_airport}`,
        href: `#/trips/${data.tripId}/flights/${f.id}`,
      });
    }
  }

  for (const s of data.segments) {
    const dep = new Date(s.departure_datetime);
    if (dateKeyIn(dep, s.departure.timezone) !== date) continue;
    out.push({
      key: `s-${s.id}`,
      kind: 'segment',
      at: dep,
      time: timeIn(dep, s.departure.timezone),
      title: `${SEGMENT_ICON[s.type] ?? '→'} ${s.departure.name} → ${s.arrival.name}`,
      detail: [s.operator, s.number, s.seat].filter(Boolean).join(' · ') || undefined,
    });
  }

  for (const st of data.stays) {
    if (st.check_in_date === date) {
      const at = new Date(st.check_in_datetime);
      out.push({ key: `ci-${st.id}`, kind: 'check_in', at, time: timeIn(at, st.place.timezone), title: `🛏 ${st.place.name}`, detail: st.place.address ?? undefined });
    }
    if (st.check_out_date === date) {
      const at = new Date(st.check_out_datetime);
      out.push({ key: `co-${st.id}`, kind: 'check_out', at, time: timeIn(at, st.place.timezone), title: `🧳 ${st.place.name}` });
    }
  }

  for (const r of data.rentals) {
    if (r.pickup_date === date) {
      const at = new Date(r.pickup_datetime);
      out.push({ key: `rp-${r.id}`, kind: 'pickup', at, time: timeIn(at, r.pickup.timezone), title: `🚙 ${r.vendor}`, detail: r.pickup.name });
    }
    if (r.dropoff_date === date) {
      const at = new Date(r.dropoff_datetime);
      out.push({ key: `rd-${r.id}`, kind: 'dropoff', at, time: timeIn(at, r.dropoff.timezone), title: `🚙 ${r.vendor}`, detail: r.dropoff.name });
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
    });
  }

  return out.sort((a, b) => {
    if (a.at && b.at) return a.at.getTime() - b.at.getTime();
    if (a.at) return -1;
    if (b.at) return 1;
    return 0;
  });
}

/** The first timed event still ahead of `now`. */
export function nextEvent(events: TodayEvent[], now: Date): TodayEvent | undefined {
  return events.find((e) => e.at && e.at.getTime() > now.getTime());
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
