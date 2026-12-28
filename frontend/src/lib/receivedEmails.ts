/* What the received-emails list says about one mail (backend/received_emails).
 * Pure: an i18n key, its values and where a tap leads, so the wording lives in
 * the locales and this stays testable. */
import type { ReceivedEmail } from '../api/client';

export type Tone = 'ok' | 'warn' | 'error';

export interface Explained {
  tone: Tone;
  key: string;
  values: Record<string, string>;
  /** Where the action button goes, if there is one. */
  href: string | null;
  actionKey: string | null;
}

/** "LA4519 FLN→GRU: missing …; LA8070 GRU→ARN: …" → "LA4519 FLN→GRU, LA8070 GRU→ARN" */
export function legsOf(detail: string | null): string {
  if (!detail) return '';
  return detail
    .split('; ')
    .map((part) => part.split(':')[0].trim())
    .filter(Boolean)
    .join(', ');
}

/** "LA4519 FLN→GRU, stays:1, rentals:2" → its parts. */
export function importedParts(detail: string | null): {
  flights: string[];
  stays: number;
  rentals: number;
  updates: number;
  others: number;
} {
  const out = { flights: [] as string[], stays: 0, rentals: 0, updates: 0, others: 0 };
  for (const part of (detail ?? '').split(', ').filter(Boolean)) {
    const m = part.match(/^(stays|rentals|updates|others):(\d+)$/);
    if (m) out[m[1] as 'stays' | 'rentals' | 'updates' | 'others'] = Number(m[2]);
    else out.flights.push(part);
  }
  return out;
}

function why(item: ReceivedEmail): { key: string; values: Record<string, string> } {
  if (item.reason === 'incomplete_legs') {
    return { key: 'received.why_incomplete', values: { flights: legsOf(item.detail) } };
  }
  if (item.reason === 'airline_no_itinerary') {
    return { key: 'received.why_airline', values: { airline: item.detail ?? '' } };
  }
  return { key: 'received.why_no_booking', values: {} };
}

export function explain(item: ReceivedEmail): Explained {
  if (item.outcome === 'error') {
    return { tone: 'error', key: 'received.error', values: {}, href: null, actionKey: null };
  }
  if (item.outcome === 'imported') {
    const parts = importedParts(item.detail);
    const tripHref = item.trip_id ? `#/trips/${item.trip_id}` : null;
    const action = tripHref ? 'received.open_trip' : null;
    if (parts.flights.length) {
      return {
        tone: 'ok',
        key: 'received.imported_flights',
        values: { flights: parts.flights.join(', ') },
        href: tripHref,
        actionKey: action,
      };
    }
    if (parts.stays || parts.rentals || parts.others) {
      return { tone: 'ok', key: 'received.imported_other', values: {}, href: tripHref, actionKey: action };
    }
    return { tone: 'ok', key: 'received.imported_known', values: {}, href: null, actionKey: null };
  }
  const w = why(item);
  if (item.outcome === 'review') {
    return {
      tone: 'warn',
      key: w.key,
      values: w.values,
      href: '#/review-emails',
      actionKey: 'received.review_action',
    };
  }
  return { tone: 'warn', key: w.key, values: w.values, href: null, actionKey: null };
}
