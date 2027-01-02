/**
 * Tests for the service worker's fetch routing.
 *
 * `sw.js` runs in a worker global, so it is loaded here against a stubbed
 * `self` / `caches` and its registered `fetch` listener is driven directly.
 * That is worth the awkwardness for one reason: the bug this pins was invisible
 * in every other layer — saving a budget on a phone showed the old figure until
 * you navigated away and back, because the GET that followed the PUT beat the
 * cache purge and was served the pre-mutation copy.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
// Vite's `?raw` gives the worker's source as a string without needing node
// globals in a browser-environment test file.
import swSource from '../../sw.js?raw';

type FetchHandler = (event: FakeFetchEvent) => void;

interface FakeFetchEvent {
  request: Request;
  respondWith: (r: Response | Promise<Response>) => void;
  waitUntil: (p: Promise<unknown>) => void;
}

/** Records the order of cache deletes against network calls. */
let timeline: string[] = [];
let fetchHandler: FetchHandler;
let cacheEntries: Map<string, Response>;

function loadServiceWorker() {
  timeline = [];
  cacheEntries = new Map();

  const cache = {
    keys: async () => [...cacheEntries.keys()].map((url) => new Request(url)),
    delete: async (req: Request | string) => {
      timeline.push('purge');
      cacheEntries.delete(typeof req === 'string' ? req : req.url);
      return true;
    },
    match: async (req: Request) => cacheEntries.get(req.url),
    put: async (req: Request, res: Response) => {
      cacheEntries.set(req.url, res);
    },
  };

  const listeners: Record<string, FetchHandler> = {};
  const self = {
    addEventListener: (type: string, fn: FetchHandler) => {
      listeners[type] = fn;
    },
    location: { origin: 'https://partiu.test' },
    clients: { claim: () => {} },
    skipWaiting: () => {},
    caches: undefined as unknown,
  };

  const caches = {
    open: async () => cache,
    keys: async () => ['partiu-api-v22'],
    delete: async () => true,
    match: async (req: Request) => cacheEntries.get(req.url),
  };

  // `fetch` is forwarded rather than captured, so a stub installed after the
  // worker is loaded is still the one it calls.
  new Function('self', 'caches', 'fetch', swSource)(
    self,
    caches,
    (...args: [RequestInfo, RequestInit?]) => globalThis.fetch(...args),
  );

  fetchHandler = listeners.fetch;
  return { cache };
}

function dispatch(request: Request): Promise<Response> {
  let responded: Promise<Response> | null = null;
  fetchHandler({
    request,
    respondWith: (r) => {
      responded = Promise.resolve(r);
    },
    waitUntil: () => {},
  });
  if (!responded) throw new Error('the worker did not respond to this request');
  return responded;
}

describe('service worker API routing', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('leaves calendar feeds and management requests to the network', () => {
    loadServiceWorker();
    for (const [path, method] of [
      ['/api/calendar-feeds/secret/travel.ics', 'GET'],
      ['/api/calendar-subscriptions', 'GET'],
      ['/api/calendar-subscriptions/1', 'DELETE'],
      ['/api/calendar%2Dsubscriptions', 'GET'],
      ['/api/calendar%2Dfeeds/secret/travel.ics', 'GET'],
      ['/api%2Fcalendar-subscriptions/1', 'DELETE'],
      ['/api%2Fcalendar-feeds%2Fsecret%2Ftrip.ics', 'GET'],
    ]) {
      let handled = false;
      fetchHandler({ request: new Request(`https://partiu.test${path}`, { method }), respondWith: () => { handled = true; }, waitUntil: () => {} });
      expect(handled).toBe(false);
    }
  });

  it('lets malformed encoded paths reach the network and keeps ordinary API routing', async () => {
    loadServiceWorker();
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}')));
    for (const path of ['/api/calendar-subscriptions/%ZZ', '/api/trips/%ZZ']) {
      let handled = false;
      fetchHandler({ request: new Request(`https://partiu.test${path}`), respondWith: () => { handled = true; }, waitUntil: () => {} });
      expect(handled).toBe(false);
    }
    const response = await dispatch(new Request('https://partiu.test/api/trips/t1'));
    expect(response.ok).toBe(true);
  });

  it('purges the API cache before a mutation resolves, not after', async () => {
    loadServiceWorker();
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        timeline.push('network');
        return new Response('{}', { status: 200 });
      }),
    );
    // Something in the cache to purge.
    cacheEntries.set('https://partiu.test/api/trips/t1/budget', new Response('{"amount":500}'));

    await dispatch(
      new Request('https://partiu.test/api/trips/t1/budget', { method: 'PUT' }),
    );

    /* The whole point: by the time the page sees the PUT resolve, the stale copy
     * is already gone. `waitUntil` made no such promise — it only keeps the
     * worker alive — so the re-read could win the race and serve the old value. */
    expect(timeline).toEqual(['network', 'purge']);
    expect(cacheEntries.size).toBe(0);
  });

  it('leaves the cache alone when the mutation fails', async () => {
    loadServiceWorker();
    vi.stubGlobal('fetch', vi.fn(async () => new Response('nope', { status: 500 })));
    cacheEntries.set('https://partiu.test/api/trips/t1/budget', new Response('{"amount":500}'));

    await dispatch(new Request('https://partiu.test/api/trips/t1/budget', { method: 'PUT' }));

    // A rejected write changed nothing on the server; dropping the cache would
    // only cost a round trip.
    expect(cacheEntries.size).toBe(1);
  });

  it('does not handle cross-origin requests at all', () => {
    loadServiceWorker();
    let responded = false;
    fetchHandler({
      request: new Request('https://basemaps.cartocdn.com/tile.png'),
      respondWith: () => {
        responded = true;
      },
      waitUntil: () => {},
    });

    /* A dropped map tile must reach the page as a network error, not as this
     * worker's JSON 503 — that is what the basemap reads as "blocked". */
    expect(responded).toBe(false);
  });
  it('leaves a trip\'s live event stream to the browser', () => {
    loadServiceWorker();
    let responded = false;
    fetchHandler({
      request: new Request('https://partiu.test/api/trips/t1/live?page=plan'),
      respondWith: () => {
        responded = true;
      },
      waitUntil: () => {},
    });
    // Cached or re-wrapped, an endless response would never reach the page.
    expect(responded).toBe(false);
  });
  /* An idea added on the phone was missing on the laptop: the write purged only
   * the phone's cache, and the laptop was served its own copy from before. */
  it.each([
    '/api/trips/t1/plan',
    '/api/trips/t1/day-notes',
    '/api/trips/t1',
    '/api/trips/t1/stays',
    '/api/trips/t1/segments',
    '/api/trips/t1/car-rentals',
    '/api/trips/t1/expenses/participants',
    '/api/trips/t1/packing',
    // The forecast: a copy days old carries no day the Today screen asks for.
    '/api/weather?lat=-27.6&lon=-48.5',
  ])(
    'reads %s from the network even when a copy is cached',
    async (path) => {
      loadServiceWorker();
      vi.stubGlobal('fetch', vi.fn(async () => new Response('"fresh"', { status: 200 })));
      cacheEntries.set(`https://partiu.test${path}`, new Response('"stale"'));

      const res = await dispatch(new Request(`https://partiu.test${path}`));

      expect(await res.text()).toBe('"fresh"');
    },
  );

  it('falls back to the cached plan when offline', async () => {
    loadServiceWorker();
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline'); }));
    cacheEntries.set('https://partiu.test/api/trips/t1/plan', new Response('"cached"'));

    const res = await dispatch(new Request('https://partiu.test/api/trips/t1/plan'));

    expect(await res.text()).toBe('"cached"');
  });

  it('returns the fresh plan even when the cache cannot be written', async () => {
    const { cache } = loadServiceWorker();
    cache.put = async () => {
      throw new DOMException('quota', 'QuotaExceededError');
    };
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.stubGlobal('fetch', vi.fn(async () => new Response('"fresh"', { status: 200 })));
    cacheEntries.set('https://partiu.test/api/trips/t1/plan', new Response('"stale"'));

    const res = await dispatch(new Request('https://partiu.test/api/trips/t1/plan'));

    expect(await res.text()).toBe('"fresh"');
  });

  it('still serves other reads stale-while-revalidate', async () => {
    loadServiceWorker();
    vi.stubGlobal('fetch', vi.fn(async () => new Response('"fresh"', { status: 200 })));
    cacheEntries.set('https://partiu.test/api/stats', new Response('"stale"'));

    const res = await dispatch(new Request('https://partiu.test/api/stats'));

    expect(await res.text()).toBe('"stale"');
  });

  it('leaves the offline copy\'s own sync reads to the network', () => {
    loadServiceWorker();
    let responded = false;
    fetchHandler({
      request: new Request('https://partiu.test/api/trips/t1/plan', { headers: { 'X-Partiu-Offline-Sync': '1' } }),
      respondWith: () => {
        responded = true;
      },
      waitUntil: () => {},
    });
    // A cached answer stored as the fresh one would freeze the offline copy.
    expect(responded).toBe(false);
  });

  it('with no network, a trip read is answered from the offline copy', async () => {
    loadServiceWorker();
    cacheEntries.set('https://partiu.test/api/trips/t1/plan', new Response('"from the offline copy"'));
    vi.stubGlobal('fetch', vi.fn(async () => {
      throw new TypeError('offline');
    }));
    const res = await dispatch(new Request('https://partiu.test/api/trips/t1/plan'));
    expect(await res.text()).toBe('"from the offline copy"');
  });
});

describe('service worker assets', () => {
  it('a file it cannot fetch or find is not answered as a success', async () => {
    loadServiceWorker();
    vi.stubGlobal('fetch', vi.fn(async () => {
      throw new TypeError('offline');
    }));
    const res = await dispatch(new Request('https://partiu.test/assets/TripPlanPage-abc.js'));
    expect(res.ok).toBe(false);
  });
});

describe('service worker install', () => {
  it('keeps the app shell from the start, so a first visit works offline', async () => {
    const added: string[] = [];
    const listeners: Record<string, (e: { waitUntil: (p: Promise<unknown>) => void }) => void> = {};
    let done: Promise<unknown> = Promise.resolve();
    const self = {
      addEventListener: (type: string, fn: (e: { waitUntil: (p: Promise<unknown>) => void }) => void) => {
        listeners[type] = fn;
      },
      location: { origin: 'https://partiu.test' },
      clients: { claim: () => {} },
      skipWaiting: () => {},
    };
    const caches = { open: async () => ({ add: async (url: string) => void added.push(url) }) };
    new Function('self', 'caches', 'fetch', swSource)(self, caches, () => {});
    listeners.install({ waitUntil: (p) => (done = p) });
    await done;
    expect(added).toEqual(['/']);
  });
});

describe('service worker updates', () => {
  it('keep the offline copy when old caches are cleaned up', async () => {
    const deleted: string[] = [];
    const listeners: Record<string, (e: { waitUntil: (p: Promise<unknown>) => void }) => void> = {};
    let done: Promise<unknown> = Promise.resolve();
    const self = {
      addEventListener: (type: string, fn: (e: { waitUntil: (p: Promise<unknown>) => void }) => void) => {
        listeners[type] = fn;
      },
      location: { origin: 'https://partiu.test' },
      clients: { claim: () => {} },
      skipWaiting: () => {},
    };
    const caches = {
      keys: async () => ['partiu-api-v1', 'partiu-static-v1', 'partiu-api-offline'],
      delete: async (name: string) => {
        deleted.push(name);
        return true;
      },
    };
    new Function('self', 'caches', 'fetch', swSource)(self, caches, () => {});
    listeners.activate({ waitUntil: (p) => (done = p) });
    await done;
    expect(deleted.sort()).toEqual(['partiu-api-v1', 'partiu-static-v1']);
  });
});
