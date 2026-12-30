import { describe, it, expect, vi, beforeEach } from 'vitest';
import { installFakeCaches } from './test-support/fakeCaches';
import {
  OFFLINE_CACHE,
  SYNC_START_DELAY_MS,
  offlineHooks,
  readOffline,
  resetOfflineSync,
  syncAll,
  syncSoon,
  tripOfPath,
  tripUrls,
} from './offline';

const json = (v: unknown, status = 200) =>
  new Response(JSON.stringify(v), { status, headers: { 'Content-Type': 'application/json' } });

describe('offline copy', () => {
  let fake: ReturnType<typeof installFakeCaches>;
  beforeEach(() => {
    fake = installFakeCaches();
    vi.restoreAllMocks();
  });

  it('a trip is every URL its pages read, documents page by page', () => {
    const urls = tripUrls('t1', { flights: [{ id: 'f1' }] }, [{ id: 'd1', page_count: 2 }], [{ id: 'b1' }]);
    expect(urls).toContain('/api/trips/t1/plan');
    expect(urls).toContain('/api/trips/t1/day-notes');
    expect(urls).toContain('/api/flights/f1/boarding-passes');
    expect(urls).toContain('/api/documents/d1/view?page=0');
    expect(urls).toContain('/api/documents/d1/view?page=1');
    expect(urls).toContain('/api/boarding-passes/b1/image');
  });

  it('the trip a write belongs to', () => {
    expect(tripOfPath('/api/trips/t1/plan/items/i1')).toBe('t1');
    expect(tripOfPath('/api/trips/t1')).toBe('t1');
    expect(tripOfPath('/api/trips/invitations/3/accept')).toBeNull();
    expect(tripOfPath('/api/flights/f1')).toBeNull();
  });

  it('a sync stores every trip, skips what the server refuses, and prunes what is gone', async () => {
    // Something from a trip deleted since the last sync.
    await (await caches.open(OFFLINE_CACHE)).put('/api/trips/old/plan', json({}));
    const fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
      expect((init?.headers as Record<string, string>)['X-Partiu-Offline-Sync']).toBe('1');
      // The screen being opened goes ahead of the copy.
      expect((init as RequestInit & { priority?: string })?.priority).toBe('low');
      if (path === '/api/trips') return json({ trips: [{ id: 't1' }] });
      if (path === '/api/trips/t1') return json({ id: 't1', flights: [] });
      if (path === '/api/trips/t1/documents') return json([{ id: 'd1', page_count: 1 }]);
      if (path === '/api/trips/t1/boarding-passes') return json([]);
      if (path === '/api/trips/t1/shares') return json({ detail: 'owner only' }, 403);
      return json({ path });
    });
    vi.stubGlobal('fetch', fetchMock);
    await syncAll(true);
    const stored = fake.paths(OFFLINE_CACHE);
    expect(stored).toContain('/api/auth/me');
    expect(stored).toContain('/api/trips/t1/plan');
    expect(stored).toContain('/api/documents/d1/view?page=0');
    expect(stored).not.toContain('/api/trips/t1/shares');
    expect(stored).not.toContain('/api/trips/old/plan');
    expect(await readOffline('/api/trips/t1')).toEqual({ id: 't1', flights: [] });
  });

  it('a second sync downloads only what changed', async () => {
    const tagged = (v: unknown, etag: string) =>
      new Response(JSON.stringify(v), { headers: { 'Content-Type': 'application/json', ETag: etag } });
    let version = 1;
    const asked: { path: string; ifNoneMatch?: string }[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string, init?: RequestInit) => {
        const sent = (init?.headers as Record<string, string>)['If-None-Match'];
        asked.push({ path, ifNoneMatch: sent });
        expect(init?.cache).toBe('no-store');
        const body =
          path === '/api/trips'
            ? { trips: [{ id: 't1' }] }
            : path === '/api/trips/t1'
              ? { id: 't1', flights: [{ id: 'f1' }] }
              : path === '/api/trips/t1/documents'
                ? [{ id: 'd1', page_count: 1 }]
                : path === '/api/trips/t1/plan'
                  ? { version }
                  : path.endsWith('/boarding-passes')
                    ? []
                    : { path };
        const etag = `W/"${path}-${path === '/api/trips/t1/plan' ? version : 0}"`;
        if (sent === etag) return new Response(null, { status: 304, headers: { ETag: etag } });
        return tagged(body, etag);
      }),
    );
    await syncAll(true);
    const first = fake.paths(OFFLINE_CACHE);
    expect(asked.filter((a) => a.path === '/api/documents/d1/view?page=0')).toHaveLength(1);

    asked.length = 0;
    version = 2; // only the plan changed
    await syncAll(true);
    // Everything but the document page was asked "changed since?";
    expect(asked.every((a) => a.ifNoneMatch)).toBe(true);
    // the page, which never changes, was not asked for at all,
    expect(asked.map((a) => a.path)).not.toContain('/api/documents/d1/view?page=0');
    // nothing unchanged was dropped, and the change came down.
    expect(fake.paths(OFFLINE_CACHE)).toEqual(first);
    expect(await readOffline('/api/trips/t1/plan')).toEqual({ version: 2 });
    expect(await readOffline('/api/trips/t1')).toEqual({ id: 't1', flights: [{ id: 'f1' }] });
    expect(fake.paths(OFFLINE_CACHE)).toContain('/api/flights/f1');
  });

  it('a trip that cannot be stored stops the run before it prunes or says it is up to date', async () => {
    const cache = await caches.open(OFFLINE_CACHE);
    await cache.put('/api/flights/old', json({ id: 'old' }));
    const put = cache.put.bind(cache);
    const failing = {
      ...cache,
      match: cache.match.bind(cache),
      keys: cache.keys.bind(cache),
      delete: cache.delete.bind(cache),
      put: async (req: RequestInfo | URL, res: Response) => {
        if (String(req) === '/api/trips/t1') throw new DOMException('full', 'QuotaExceededError');
        return put(req, res);
      },
    } as Cache;
    vi.spyOn(caches, 'open').mockResolvedValue(failing);
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/trips') return json({ trips: [{ id: 't1' }] });
        if (path === '/api/trips/t1') return json({ id: 't1', flights: [] });
        return json([]);
      }),
    );
    const before = localStorage.getItem('partiu.offline.syncedAt');
    await syncAll(true);
    expect(fake.paths(OFFLINE_CACHE)).toContain('/api/flights/old');
    expect(localStorage.getItem('partiu.offline.syncedAt')).toBe(before);
  });

  it('a sync the network dropped out of keeps what it did not reach', async () => {
    await (await caches.open(OFFLINE_CACHE)).put('/api/trips/t1/plan', json({ items: ['kept'] }));
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/trips') return json({ trips: [{ id: 't1' }] });
        if (path === '/api/trips/t1/plan') throw new TypeError('network');
        if (path === '/api/trips/t1') return json({ id: 't1', flights: [] });
        return json([]);
      }),
    );
    await syncAll(true);
    expect(await readOffline('/api/trips/t1/plan')).toEqual({ items: ['kept'] });
  });

  it('signed out or offline, a sync changes nothing', async () => {
    await (await caches.open(OFFLINE_CACHE)).put('/api/trips/t1/plan', json({ items: [] }));
    vi.stubGlobal('fetch', vi.fn(async () => json({ detail: 'no' }, 401)));
    await syncAll(true);
    expect(fake.paths(OFFLINE_CACHE)).toEqual(['/api/trips/t1/plan']);
  });

  it('a sync sends the queue first and puts waiting edits back on each trip it stored', async () => {
    const order: string[] = [];
    offlineHooks.beforeSync = async () => void order.push('flush');
    offlineHooks.afterTripStored = async (id) => void order.push(`reapply ${id}`);
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/trips') return json({ trips: [{ id: 't1' }] });
        if (path === '/api/trips/t1') return json({ id: 't1', flights: [] });
        return json([]);
      }),
    );
    await syncAll(true);
    expect(order).toEqual(['flush', 'reapply t1']);
    offlineHooks.beforeSync = async () => {};
    offlineHooks.afterTripStored = async () => {};
  });

  it("a sync for the previous account stops writing when the account changes", async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/trips') {
          resetOfflineSync(); // signed out while the sync was running
          return json({ trips: [{ id: 't1' }] });
        }
        return json({ id: 't1', flights: [] });
      }),
    );
    await syncAll(true);
    expect(fake.paths(OFFLINE_CACHE)).not.toContain('/api/trips/t1');
  });

  it('a sign-in during the previous account\'s sync still gets its own run', async () => {
    let followUp: Promise<void> | null = null;
    let first = true;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string) => {
        if (path === '/api/trips' && first) {
          first = false;
          resetOfflineSync(); // the account changes while the first run is out
          followUp = syncAll(true); // the new sign-in asks for a sync (not awaited here)
        }
        if (path === '/api/trips') return json({ trips: [{ id: 't2' }] });
        if (path === '/api/trips/t2') return json({ id: 't2', flights: [] });
        return json([]);
      }),
    );
    await syncAll(true);
    await followUp;
    expect(fake.paths(OFFLINE_CACHE)).toContain('/api/trips/t2');
  });

  it('the copy waits for the screen being opened, and runs once however often asked', async () => {
    vi.useFakeTimers();
    try {
      const fetchMock = vi.fn(async () => json({}, 401));
      vi.stubGlobal('fetch', fetchMock);
      syncSoon(false);
      syncSoon(true);
      await vi.advanceTimersByTimeAsync(SYNC_START_DELAY_MS - 1);
      expect(fetchMock).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(1);
      // Forced (one ask was), and once: the app-wide reads, a single time each.
      const calls = fetchMock.mock.calls.map((c) => String((c as unknown[])[0]));
      expect(calls.filter((p) => p === '/api/auth/me')).toHaveLength(1);
    } finally {
      vi.useRealTimers();
    }
  });
});
