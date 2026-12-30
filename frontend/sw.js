/**
 * Service Worker for Partiu PWA.
 *
 * Strategies:
 *   - GET /api/auth/*      → network-first (session state must always be fresh)
 *   - GET /api/trips/:id/plan, /day-notes → network-first (edited from several devices;
 *                            see the fetch listener)
 *   - GET /api/trips/:id/live → not handled (a live event stream)
 *   - GET with X-Partiu-Offline-Sync → not handled (the offline copy's own reads)
 *   - offline, any GET /api/* → the trip's offline copy (partiu-api-offline) first
 *   - GET /api/*           → stale-while-revalidate (serve cache instantly, update in background)
 *   - non-GET /api/*       → pass-through, wiping the API cache *before* answering, so the
 *                            re-read that follows a mutation cannot be served a stale copy
 *   - /assets/*            → cache-first (content-hashed filenames)
 *   - everything else      → network-first (app shell, always get latest deploy)
 *
 * Cross-origin requests are not handled at all — see the fetch listener.
 */

const CACHE_VERSION = 'v23';
const STATIC_CACHE = `partiu-static-${CACHE_VERSION}`;
const API_CACHE = `partiu-api-${CACHE_VERSION}`;
// Every trip's offline copy, written by the page (src/lib/offline.ts) and
// never purged by a write — the API cache above is wiped after every
// mutation, so it cannot be what a trip is read from on a plane. Kept across
// worker updates; cleared with the API cache when the account changes.
const OFFLINE_CACHE = 'partiu-api-offline';
// The page's sync reads: straight to the network, never a cached copy.
const SYNC_HEADER = 'x-partiu-offline-sync';

/** Read with network-first: see the fetch listener. */
// One trip and everything under it: another person on it can change any of
// it while a page is open (the live stream says so), and a re-read — or the
// trip page's Refresh — made because they did must not be handed the copy
// from before. Still served from the cache when offline.
const PLANNER_PATH = /^\/api\/trips\/[^/]+(\/|$)/;

const LIVE_PATH = /^\/api\/trips\/[^/]+\/live$/;
// The forecast: the server caches it for an hour, so the network decides how
// fresh it is; a cached copy days old would carry no day the page asks for.
const WEATHER_PATH = /^\/api\/weather$/;
const API_CACHE_MAX = 150;   // max cached GET /api/* responses
const STATIC_CACHE_MAX = 200; // max cached static assets (the whole build is ~50 files, all kept for offline use)

const trimInProgress = new Set();

// ---- Install: skip waiting immediately ----
self.addEventListener('install', (event) => {
  self.skipWaiting();
  // Keep the app shell from the start. It is otherwise stored only when a
  // page is opened under this worker's control — which on a first visit
  // happens only after the page has loaded, so an offline start right after
  // would have no app at all. (A reload on takeover used to do that by
  // accident; main.ts no longer reloads on a first install.)
  event.waitUntil(
    caches.open(STATIC_CACHE)
      .then((cache) => cache.add('/'))
      .catch(() => {}) // a failed fetch must not stop the install
  );
});

// ---- Activate: clean up old caches ----
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.filter((k) => k !== STATIC_CACHE && k !== API_CACHE && k !== OFFLINE_CACHE)
            .map((k) => caches.delete(k))
      )
    )
  );
  self.clients.claim();
});

// ---- Fetch: routing strategy ----
self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

  // Third-party requests — map tiles, above all — go straight to the network.
  // The catch-all below is meant for the app shell, but it was matching on
  // pathname alone and so swallowed basemap tiles too, answering a dropped one
  // with a JSON 503. That turns a blip the browser would have retried into a
  // hard image error, which is exactly what the map reads as "this basemap is
  // blocked". Nothing cross-origin is cacheable here anyway: these are no-cors
  // requests, so the responses are opaque.
  if (url.origin !== self.location.origin) return;

  // Work from a decoded path when deciding cache policy. URL.pathname keeps
  // percent escapes, so encoded separators or letters must not bypass the
  // credential/feed exclusion below. Invalid escapes are left to the network.
  let routingPath;
  try {
    routingPath = decodeURIComponent(url.pathname);
  } catch {
    return;
  }

  // Calendar credentials and feeds must never enter caches or the offline outbox.
  if (/^\/api\/(calendar-subscriptions|calendar-feeds)(\/|$)/.test(routingPath)) return;

  if (url.pathname.startsWith('/api/')) {
    // A trip's live stream (Server-Sent Events) never goes through the
    // worker: caching or re-wrapping it would buffer an endless response, and
    // the stream is only meaningful live.
    if (LIVE_PATH.test(url.pathname)) return;

    // The offline copy's own reads must see the server, not this worker's
    // cache: storing a cached copy as the fresh one would freeze it.
    if (event.request.headers.get(SYNC_HEADER)) return;

    // Mutations pass through unchanged, but any successful one invalidates the
    // whole API cache — otherwise a GET right after a POST/PATCH/DELETE can be
    // served stale-while-revalidate's "stale" copy from before the mutation.
    //
    // The purge is **awaited before the response is handed back**, not run in
    // `waitUntil`. `waitUntil` only keeps the worker alive; it makes no promise
    // about finishing before the next fetch, so the page's re-read could — and
    // did — race it and win, serving the pre-mutation copy. Saving a budget
    // showed the old figure until you navigated away and back, because the GET
    // that followed the PUT beat the purge to the cache.
    //
    // Awaiting costs one local CacheStorage sweep on the mutation's path and
    // buys a real ordering guarantee: by the time the page sees the mutation
    // resolve, there is nothing stale left to serve it.
    if (event.request.method !== 'GET') {
      event.respondWith(
        (async () => {
          const response = await fetch(event.request);
          if (response.ok) await purgeApiCache();
          return response;
        })()
      );
      return;
    }

    // Auth endpoints are always network-first so session state is never stale
    if (url.pathname.startsWith('/api/auth/')) {
      event.respondWith(networkFirst(event.request, API_CACHE));
      return;
    }

    // The planner and the day notes are edited from more than one device — an
    // idea typed on the phone, dragged onto a day on the laptop. The purge
    // above only clears the cache of the device that wrote, so the *other*
    // one was handed its own stale copy on the next visit: the phone's item
    // was missing on the laptop, which reads exactly like "it did not save".
    // Worse, a note blurred on top of that stale copy overwrites what the
    // other device wrote. The cache is still the answer when offline.
    if (PLANNER_PATH.test(url.pathname) || WEATHER_PATH.test(url.pathname)) {
      event.respondWith(networkFirst(event.request, API_CACHE));
      return;
    }

    // All other GET API calls: serve stale immediately, revalidate in background
    event.respondWith(staleWhileRevalidate(event.request, API_CACHE));
    return;
  }

  // Hashed static assets (/assets/*): cache-first — filenames change on deploy
  if (url.pathname.startsWith('/assets/')) {
    event.respondWith(cacheFirst(event.request, STATIC_CACHE));
    return;
  }

  // HTML / navigation: network-first so the app shell is always fresh after a deploy
  event.respondWith(networkFirst(event.request, STATIC_CACHE));
});

// ---- Strategies ----

async function cacheFirst(request, cacheName) {
  const cached = await caches.match(request);
  if (cached) return cached;

  try {
    const response = await fetch(request);
    if (response.ok) {
      const cache = await caches.open(cacheName);
      await cache.put(request, response.clone());
      try { await trimCache(cache, STATIC_CACHE_MAX); } catch (e) { console.warn('[SW] trimCache error', e); }
    }
    return response;
  } catch {
    // Not a 200: the page's warm-up (lib/offline.ts) must not count a
    // missing file as kept, nor a module load take HTML for code.
    return new Response('<h1>Offline</h1>', {
      status: 503,
      headers: { 'Content-Type': 'text/html' },
    });
  }
}

async function networkFirst(request, cacheName) {
  let response;
  try {
    response = await fetch(request);
  } catch {
    response = null;
  }
  if (response) {
    // A cache that cannot be written (quota) must not turn a fresh answer
    // into the stale fallback below.
    if (response.ok) {
      try {
        const cache = await caches.open(cacheName);
        await cache.put(request, response.clone());
        await trimCache(cache, API_CACHE_MAX);
      } catch (e) {
        console.warn('[SW] cache write failed', e);
      }
    }
    return response;
  }
  const cached = await offlineMatch(request);
  if (cached) return cached;
  return new Response(JSON.stringify({ error: 'Offline' }), {
    headers: { 'Content-Type': 'application/json' },
    status: 503,
  });
}

/** With no network: the trip's offline copy first (kept fresh on purpose),
 * then whatever any cache holds. */
async function offlineMatch(request) {
  try {
    const offline = await caches.open(OFFLINE_CACHE);
    const hit = await offline.match(request);
    if (hit) return hit;
  } catch {
    // fall through
  }
  return caches.match(request);
}

async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);

  // Always kick off a background network fetch to keep the cache warm
  const networkFetch = fetch(request)
    .then(async (response) => {
      if (response.ok) {
        await cache.put(request, response.clone());
        try { await trimCache(cache, API_CACHE_MAX); } catch (e) { console.warn('[SW] trimCache error', e); }
      }
      return response;
    })
    .catch(() => null);

  // Return stale immediately if available; background fetch will update the cache
  if (cached) return cached;

  // No cached copy — must wait for the network
  const response = await networkFetch;
  if (response) return response;
  // Offline, and not in this cache: a trip's offline copy may have it.
  const offline = await offlineMatch(request);
  if (offline) return offline;
  return new Response(JSON.stringify({ error: 'Offline' }), {
    headers: { 'Content-Type': 'application/json' },
    status: 503,
  });
}

async function purgeApiCache() {
  try {
    const cache = await caches.open(API_CACHE);
    const keys = await cache.keys();
    await Promise.all(keys.map((k) => cache.delete(k)));
  } catch (e) {
    console.warn('[SW] purgeApiCache failed', e);
  }
}

// ---- Cache size management ----

async function trimCache(cache, maxEntries) {
  if (trimInProgress.has(cache)) return;
  trimInProgress.add(cache);
  try {
    const keys = await cache.keys();
    if (keys.length > maxEntries) {
      // Cache API returns keys in insertion order; delete the oldest excess
      const toDelete = keys.slice(0, keys.length - maxEntries);
      await Promise.all(toDelete.map((k) => cache.delete(k)));
    }
  } catch (e) {
    console.warn('[SW] trimCache failed', e);
  } finally {
    trimInProgress.delete(cache);
  }
}

// ---- Push notifications ----
self.addEventListener('push', (event) => {
  console.log('[SW] push event received', event.data ? 'with data' : 'no data');
  if (!event.data) return;

  let payload = { title: 'Partiu', body: '', url: '/' };
  try {
    payload = { ...payload, ...event.data.json() };
  } catch {
    payload.body = event.data.text();
  }

  console.log('[SW] showing notification:', payload.title);
  const badgeCount = typeof payload.badge === 'number' ? payload.badge : undefined;
  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      icon: '/icon-192.png',
      data: { url: payload.url },
    }).then(() => {
      console.log('[SW] notification shown OK');
      if (badgeCount !== undefined && 'setAppBadge' in self.registration) {
        return self.registration.setAppBadge(badgeCount);
      }
    }).catch((err) => {
      console.error('[SW] showNotification failed:', err);
    })
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = event.notification.data?.url || '/';

  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clients) => {
      for (const client of clients) {
        if (client.url.includes(self.location.origin) && 'focus' in client) {
          client.postMessage({ type: 'navigate', url });
          return client.focus();
        }
      }
      return self.clients.openWindow(url);
    })
  );
});
