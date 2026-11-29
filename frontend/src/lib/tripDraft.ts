/**
 * The dates of an AI trip draft, worked out from its start and each stop's
 * nights — the same arithmetic the server uses when it creates the trip
 * (backend/suggestions/trip_draft.create), so what the page shows is what
 * gets written.
 */
import type { DraftStop } from '../api/types';

export function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

/** Each stop's arrival and departure day: one leaves the day the next arrives. */
export function stopSpans(start: string, stops: Pick<DraftStop, 'nights'>[]): { from: string; to: string }[] {
  let day = start;
  return stops.map((s) => {
    const to = addDays(day, s.nights);
    const span = { from: day, to };
    day = to;
    return span;
  });
}

export function totalNights(stops: Pick<DraftStop, 'nights'>[]): number {
  return stops.reduce((n, s) => n + s.nights, 0);
}

/** The date an idea lands on: its day of the stop, never past the last night. */
export function ideaDate(from: string, nights: number, day: number): string {
  return addDays(from, Math.min(Math.max(1, day), nights) - 1);
}
