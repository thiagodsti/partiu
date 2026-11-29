import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const beat = vi.fn();
const leave = vi.fn();
vi.mock('../api/client', () => ({ presenceApi: { beat: (...a: unknown[]) => beat(...a), leave: (...a: unknown[]) => leave(...a) } }));

import { initialOf, watchTrip } from './presence';

const answer = (over: Record<string, unknown> = {}) => ({
  viewers: [],
  revision: 0,
  generation: 'g1',
  changed_by_others: false,
  changed_by: null,
  heartbeat_seconds: 15,
  ...over,
});

describe('presence', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    beat.mockReset();
    leave.mockReset();
  });
  afterEach(() => vi.useRealTimers());

  it('reports viewers, then a change by someone else since the last read', async () => {
    const onViewers = vi.fn();
    const onChange = vi.fn();
    beat.mockResolvedValueOnce(answer({ viewers: [{ user_id: 2, username: 'barbara', page: 'plan' }], revision: 3 }));
    beat.mockResolvedValueOnce(answer({ revision: 4, changed_by_others: true, changed_by: 'barbara' }));
    const stop = watchTrip('t1', 'plan', { onViewers, onChange });
    await vi.advanceTimersByTimeAsync(0);
    expect(onViewers).toHaveBeenCalledWith([{ user_id: 2, username: 'barbara', page: 'plan' }]);
    expect(beat).toHaveBeenLastCalledWith('t1', expect.any(String), 'plan', null, null);
    expect(onChange).not.toHaveBeenCalled(); // the first answer is the baseline

    await vi.advanceTimersByTimeAsync(15_000);
    expect(beat).toHaveBeenLastCalledWith('t1', expect.any(String), 'plan', 3, 'g1');
    expect(onChange).toHaveBeenCalledWith('barbara');
    stop();
    expect(leave).toHaveBeenCalledWith('t1', expect.any(String));
  });

  it('stops beating once stopped', async () => {
    beat.mockResolvedValue(answer());
    const stop = watchTrip('t1', 'trip', { onViewers: vi.fn() });
    await vi.advanceTimersByTimeAsync(0);
    stop();
    const calls = beat.mock.calls.length;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(beat.mock.calls.length).toBe(calls);
  });

  it('a failed heartbeat shows nobody and tries again', async () => {
    const onViewers = vi.fn();
    beat.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(answer());
    const stop = watchTrip('t1', 'today', { onViewers });
    await vi.advanceTimersByTimeAsync(0);
    expect(onViewers).toHaveBeenCalledWith([]);
    await vi.advanceTimersByTimeAsync(15_000);
    expect(beat).toHaveBeenCalledTimes(2);
    stop();
  });

  it('one heartbeat at a time, even when the tab comes back mid-request', async () => {
    let release!: (v: unknown) => void;
    beat.mockImplementationOnce(() => new Promise((r) => (release = r)));
    beat.mockResolvedValue(answer());
    const stop = watchTrip('t1', 'plan', { onViewers: vi.fn() });
    document.dispatchEvent(new Event('visibilitychange')); // visible again
    expect(beat).toHaveBeenCalledTimes(1); // the second waits for the first
    release(answer());
    await vi.advanceTimersByTimeAsync(0);
    expect(beat).toHaveBeenCalledTimes(2); // then runs once, not as a second loop
    await vi.advanceTimersByTimeAsync(15_000);
    expect(beat).toHaveBeenCalledTimes(3);
    stop();
  });

  it('the initial is the first letter, upper-cased', () => {
    expect(initialOf('thiago')).toBe('T');
    expect(initialOf(' bárbara')).toBe('B');
    expect(initialOf('élise')).toBe('É');
  });
});
