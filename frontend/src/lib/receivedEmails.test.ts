import { describe, it, expect } from 'vitest';
import { explain, importedParts, legsOf } from './receivedEmails';
import type { ReceivedEmail } from '../api/client';

function item(over: Partial<ReceivedEmail>): ReceivedEmail {
  return {
    message_id: '<m@t>',
    subject: 's',
    sender: 'a@b.c',
    email_date: null,
    received_at: '2026-12-28T10:00:00+00:00',
    outcome: 'nothing',
    reason: 'no_booking',
    detail: null,
    trip_id: null,
    trip_name: null,
    seen: false,
    ...over,
  };
}

describe('legsOf', () => {
  it('keeps the leg labels and drops the reasons', () => {
    expect(legsOf('LA4519 FLN→GRU: missing time; LA8070 GRU→ARN: missing time')).toBe(
      'LA4519 FLN→GRU, LA8070 GRU→ARN',
    );
    expect(legsOf(null)).toBe('');
  });
});

describe('importedParts', () => {
  it('splits flights from counters', () => {
    expect(importedParts('LA1 FLN→GRU, stays:1, rentals:2')).toEqual({
      flights: ['LA1 FLN→GRU'],
      stays: 1,
      rentals: 2,
      updates: 0,
      others: 0,
    });
  });
});

describe('explain', () => {
  it('an imported flight links to its trip', () => {
    const e = explain(item({ outcome: 'imported', reason: null, detail: 'LA1 FLN→GRU', trip_id: 't1' }));
    expect(e).toMatchObject({ tone: 'ok', key: 'received.imported_flights', href: '#/trips/t1' });
    expect(e.values.flights).toBe('LA1 FLN→GRU');
  });

  it('a flight already stored says so, without a link', () => {
    const e = explain(item({ outcome: 'imported', reason: null, detail: 'updates:1' }));
    expect(e).toMatchObject({ key: 'received.imported_known', href: null });
  });

  it('a stay is imported too', () => {
    expect(explain(item({ outcome: 'imported', reason: null, detail: 'stays:1' })).key).toBe(
      'received.imported_other',
    );
  });

  it('missing data names the legs', () => {
    const e = explain(item({ reason: 'incomplete_legs', detail: 'LA4519 FLN→ARN: missing' }));
    expect(e).toMatchObject({ tone: 'warn', key: 'received.why_incomplete', href: null });
    expect(e.values.flights).toBe('LA4519 FLN→ARN');
  });

  it('a known airline without an itinerary names the airline', () => {
    const e = explain(item({ reason: 'airline_no_itinerary', detail: 'LATAM' }));
    expect(e).toMatchObject({ key: 'received.why_airline', values: { airline: 'LATAM' } });
  });

  it('a mail on the review list links there', () => {
    const e = explain(item({ outcome: 'review' }));
    expect(e).toMatchObject({ href: '#/review-emails', actionKey: 'received.review_action' });
  });

  it('an error', () => {
    expect(explain(item({ outcome: 'error', reason: null })).tone).toBe('error');
  });
});
