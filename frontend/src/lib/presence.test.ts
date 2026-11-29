import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

vi.mock('../api/client', () => ({
  liveUrl: (tripId: string, page: string, last: string | null) => `/api/trips/${tripId}/live?page=${page}${last ? `&last_event_id=${last}` : ''}`,
}));

import { initialOf, watchTrip } from './presence';

/** A stand-in EventSource the test drives by hand. */
class FakeSource {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  static all: FakeSource[] = [];
  readyState = 1;
  onmessage: ((e: MessageEvent) => void) | null = null;
  onerror: (() => void) | null = null;
  listeners: Record<string, () => void> = {};
  constructor(public url: string) {
    FakeSource.all.push(this);
  }
  addEventListener(type: string, fn: () => void) {
    this.listeners[type] = fn;
  }
  close() {
    this.readyState = 2;
  }
  send(data: unknown, id = '') {
    this.onmessage?.(new MessageEvent('message', { data: JSON.stringify(data), lastEventId: id }));
  }
}

const barbara = { user_id: 2, username: 'barbara', page: 'plan' as const };

describe('presence', () => {
  beforeEach(() => {
    FakeSource.all = [];
    vi.stubGlobal('EventSource', FakeSource);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('shows who is there, and tells a change by someone else but not your own', () => {
    const onViewers = vi.fn();
    const onChange = vi.fn();
    const stop = watchTrip('t1', 'plan', { onViewers, onChange });
    const es = FakeSource.all[0];
    expect(es.url).toBe('/api/trips/t1/live?page=plan');
    es.send({ type: 'hello', viewers: [barbara], revision: 3, changed: false, changed_by: null }, 'g:3');
    expect(onViewers).toHaveBeenLastCalledWith([barbara]);
    expect(onChange).not.toHaveBeenCalled();
    es.send({ type: 'change', revision: 4, by: 'thiago', mine: true }, 'g:4');
    expect(onChange).not.toHaveBeenCalled();
    es.send({ type: 'change', revision: 5, by: 'barbara', mine: false }, 'g:5');
    expect(onChange).toHaveBeenCalledWith('barbara');
    es.send({ type: 'presence', viewers: [] }, 'g:5');
    expect(onViewers).toHaveBeenLastCalledWith([]);
    stop();
    expect(es.readyState).toBe(FakeSource.CLOSED);
  });

  it('a hidden tab closes its stream and reopens it from the last event', () => {
    const stop = watchTrip('t1', 'trip', { onViewers: vi.fn() });
    FakeSource.all[0].send({ type: 'hello', viewers: [], revision: 7, changed: false, changed_by: null }, 'g:7');
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
    document.dispatchEvent(new Event('visibilitychange'));
    expect(FakeSource.all[0].readyState).toBe(FakeSource.CLOSED);
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => false });
    document.dispatchEvent(new Event('visibilitychange'));
    expect(FakeSource.all).toHaveLength(2);
    expect(FakeSource.all[1].url).toBe('/api/trips/t1/live?page=trip&last_event_id=g:7');
    stop();
  });

  it('a reconnect that missed someone else\'s change reports it', () => {
    const onChange = vi.fn();
    const stop = watchTrip('t1', 'plan', { onViewers: vi.fn(), onChange });
    FakeSource.all[0].send({ type: 'hello', viewers: [], revision: 9, changed: true, changed_by: 'barbara' }, 'g:9');
    expect(onChange).toHaveBeenCalledWith('barbara');
    stop();
  });

  it('taken off the trip, it stops for good', () => {
    const onViewers = vi.fn();
    const stop = watchTrip('t1', 'plan', { onViewers });
    FakeSource.all[0].listeners.gone();
    expect(FakeSource.all[0].readyState).toBe(FakeSource.CLOSED);
    expect(onViewers).toHaveBeenLastCalledWith([]);
    stop();
  });

  it('a dropped connection clears the badges until the next hello', () => {
    const onViewers = vi.fn();
    const stop = watchTrip('t1', 'plan', { onViewers });
    const es = FakeSource.all[0];
    es.send({ type: 'hello', viewers: [barbara], revision: 1, changed: false, changed_by: null }, 'g:1');
    es.readyState = FakeSource.CONNECTING;
    es.onerror?.();
    expect(onViewers).toHaveBeenLastCalledWith([]);
    expect(FakeSource.all).toHaveLength(1); // the browser retries, not us
    stop();
  });

  it('reports the first open once, not on reconnects', () => {
    const onOpen = vi.fn();
    const stop = watchTrip('t1', 'plan', { onViewers: vi.fn(), onOpen });
    const hello = { type: 'hello', viewers: [], revision: 1, changed: false, changed_by: null };
    FakeSource.all[0].send(hello, 'g:1');
    FakeSource.all[0].send(hello, 'g:1');
    expect(onOpen).toHaveBeenCalledTimes(1);
    stop();
  });

  it('a stream the server refused is tried again, backing off', () => {
    vi.useFakeTimers();
    const stop = watchTrip('t1', 'plan', { onViewers: vi.fn() });
    const first = FakeSource.all[0];
    first.readyState = FakeSource.CLOSED;
    first.onerror?.();
    vi.advanceTimersByTime(2_999);
    expect(FakeSource.all).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(FakeSource.all).toHaveLength(2);
    const second = FakeSource.all[1];
    second.readyState = FakeSource.CLOSED;
    second.onerror?.();
    vi.advanceTimersByTime(5_999);
    expect(FakeSource.all).toHaveLength(2); // 6 s the second time
    vi.advanceTimersByTime(1);
    expect(FakeSource.all).toHaveLength(3);
    stop();
    vi.advanceTimersByTime(120_000);
    expect(FakeSource.all).toHaveLength(3);
    vi.useRealTimers();
  });

  it('the initial is the first letter, upper-cased', () => {
    expect(initialOf('thiago')).toBe('T');
    expect(initialOf(' bárbara')).toBe('B');
    expect(initialOf('élise')).toBe('É');
  });
});
