/**
 * Where a place search for one day of the trip should look first.
 *
 * The sight search (Photon, `kind=poi`) ranks results near a point; without
 * one, "temple" on a Beijing day offered temples anywhere. The day's city wins
 * (the planner stop slept in that day), then the night's hotel, then the
 * morning's check-out, then a place already on that day, then the caller's
 * fallback (the planner uses the middle of the route). It is only a ranking:
 * typing another city ("temple chengdu") still finds that city's places.
 */
import type { TripStay } from '../api/types';

/** How far a day's place search reaches from its point: a city and the day
 * trips around it (the Great Wall's sections lie 70–130 km from Beijing). */
export const DAY_RADIUS_KM = 150;

export interface Point {
  lat: number;
  lon: number;
}

interface MaybePoint {
  lat?: number | null;
  lon?: number | null;
}

const point = (p: MaybePoint | undefined | null): Point | null =>
  p && p.lat != null && p.lon != null ? { lat: p.lat, lon: p.lon } : null;

export function dayBias(
  date: string | null,
  /** The day's cities, the one slept in first. */
  cities: (MaybePoint | undefined)[],
  stays: TripStay[],
  /** Places already on that day. */
  placed: MaybePoint[] = [],
  fallback: Point | null = null,
): Point | null {
  if (!date) return fallback;
  for (const c of cities) {
    const p = point(c);
    if (p) return p;
  }
  const tonight = stays.find((s) => s.check_in_date <= date && date < s.check_out_date && point(s.place));
  if (tonight) return point(tonight.place);
  const leaving = stays.find((s) => s.check_out_date === date && point(s.place));
  if (leaving) return point(leaving.place);
  for (const p of placed) {
    const found = point(p);
    if (found) return found;
  }
  return fallback;
}
