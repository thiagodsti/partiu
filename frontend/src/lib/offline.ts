/**
 * Offline copies of every trip, kept so the app works on a plane or abroad
 * without data (decided with the user on 2026-11-29: every trip, always —
 * measured on the real install, all 31 trips with their documents come to
 * under 10 MB).
 *
 * **The copy.** For each trip, the exact GET responses its pages ask for —
 * the trip, legs, stays, rentals, plan, notes, expenses, packing, documents
 * (every rendered page), boarding passes (with their images), each flight —
 * plus the few app-wide reads a cold start needs (`/api/auth/me`, the trips
 * list). They live in their own cache, `OFFLINE_CACHE`, which a write never
 * purges (the service worker wipes `partiu-api-v*` after every mutation, so
 * that cache cannot hold anything for long). The pages need no change: they
 * ask for the same URLs, and `sw.js` answers from this cache when the network
 * is gone. The name starts with `partiu-api-` on purpose: `apiCache.ts` clears
 * every such cache when the account changes, so one person's offline trips
 * never reach the next person on a shared phone.
 *
 * **Keeping it fresh.** `syncAll` goes over every trip a few seconds after
 * the app starts signed in, comes back online or into view (at most every few
 * minutes), and periodically, at low priority so the screen being opened
 * goes first. Only what changed is downloaded: each read sends back the ETag
 * of the copy it has and an unchanged one is answered with a bodiless 304
 * (backend/etag.py), and documents' pages and boarding-pass images, which
 * never change, are not asked for again at all. After a write the trip it
 * touched is
 * re-downloaded alone (`scheduleTripSync`). Sync reads bypass the service
 * worker (`SYNC_HEADER`), so they always come from the network rather than a
 * stale cached copy. Trips that no longer exist are pruned at the end of a
 * full sync.
 */

import { writable } from 'svelte/store';

export const OFFLINE_CACHE = 'partiu-api-offline';
/** Sync reads carry this header; `sw.js` lets them go straight to the network. */
export const SYNC_HEADER = 'X-Partiu-Offline-Sync';
const SYNCED_AT_KEY = 'partiu.offline.syncedAt';
const MIN_FULL_SYNC_GAP_MS = 5 * 60_000;
const PERIODIC_SYNC_MS = 15 * 60_000;
const TRIP_SYNC_DELAY_MS = 2_000;
/** How long the copy waits after the app opens, comes back online or into
 * view: the screen being opened goes first. A full copy is hundreds of reads
 * that would otherwise queue in front of it, which from far away (the server
 * in Sweden, a guest in Brazil) left that screen waiting for seconds. */
export const SYNC_START_DELAY_MS = 5_000;

/** What the outbox plugs in (it imports this module, not the reverse): a
 * sync waits for queued edits to be sent first, and puts the ones still
 * waiting back on a trip it has just re-downloaded — otherwise the server's
 * copy, which does not have them yet, would erase them from the screen. */
export const offlineHooks: {
  beforeSync: () => Promise<void>;
  afterTripStored: (tripId: string) => Promise<void>;
} = {
  beforeSync: async () => {},
  afterTripStored: async () => {},
};

/** Bumped when the account changes: a sync already under way for the
 * previous person stops writing. */
let epoch = 0;

/** Forget the previous account's sync (the caches themselves are cleared by
 * apiCache.purgeApiCache). */
export function resetOfflineSync(): void {
  epoch++;
  lastFull = 0;
  offlineSyncedAt.set(null);
}

/** When the offline copy was last brought up to date (ISO), for the banner. */
export const offlineSyncedAt = writable<string | null>(readSyncedAt());

function readSyncedAt(): string | null {
  try {
    return localStorage.getItem(SYNCED_AT_KEY);
  } catch {
    return null;
  }
}

function writeSyncedAt(iso: string) {
  try {
    localStorage.setItem(SYNCED_AT_KEY, iso);
  } catch {
    // Only the banner's "updated at" is lost.
  }
  offlineSyncedAt.set(iso);
}

const hasCaches = () => typeof caches !== 'undefined';

/** A JSON value from the offline copy, or null. */
export async function readOffline<T>(path: string): Promise<T | null> {
  if (!hasCaches()) return null;
  try {
    const cache = await caches.open(OFFLINE_CACHE);
    const hit = await cache.match(path);
    return hit ? ((await hit.json()) as T) : null;
  } catch {
    return null;
  }
}

/** Replace a JSON value in the offline copy (the outbox patches it this way). */
export async function writeOffline(path: string, value: unknown): Promise<void> {
  if (!hasCaches()) return;
  try {
    const cache = await caches.open(OFFLINE_CACHE);
    await cache.put(
      path,
      new Response(JSON.stringify(value), { headers: { 'Content-Type': 'application/json' } }),
    );
  } catch {
    // A full disk costs the offline copy, never the edit itself.
  }
}

interface TripRefs {
  flights?: { id: string | number }[];
}
interface DocRef {
  id: string;
  page_count: number;
}
interface PassRef {
  id: string | number;
}

/** Every URL the pages of one trip read. Pure, so it can be tested. */
export function tripUrls(tripId: string, trip: TripRefs, docs: DocRef[], passes: PassRef[]): string[] {
  const base = `/api/trips/${tripId}`;
  const urls = [
    base,
    `${base}/segments`,
    `${base}/stays`,
    `${base}/car-rentals`,
    `${base}/plan`,
    `${base}/day-notes`,
    `${base}/expenses`,
    `${base}/expenses/participants`,
    `${base}/expenses/balances`,
    `${base}/budget`,
    `${base}/packing`,
    `${base}/guests`,
    `${base}/shares`,
    `${base}/documents`,
    `${base}/boarding-passes`,
    `${base}/image`,
  ];
  for (const f of trip.flights ?? []) {
    urls.push(`/api/flights/${f.id}`, `/api/flights/${f.id}/boarding-passes`, `/api/flights/${f.id}/aircraft`);
  }
  for (const d of docs) {
    for (let p = 0; p < Math.max(1, d.page_count); p++) urls.push(`/api/documents/${d.id}/view?page=${p}`);
  }
  for (const b of passes) urls.push(`/api/boarding-passes/${b.id}/image`);
  return urls;
}

/** Reads a cold start needs whatever page it opens on. */
export const APP_URLS = [
  '/api/auth/me',
  '/api/trips',
  '/api/trips/invitations',
  '/api/suggestions/status',
  '/api/notifications/inbox/count',
];

/** A sync run's bookkeeping: what it stored, and whether the network ever
 * failed — a run the network dropped out of must not prune what it did not
 * get to. */
interface Run {
  kept: Set<string>;
  incomplete: boolean;
  /** The account epoch the run started in; a change stops its writes. */
  epoch: number;
}

/** Documents' pages and boarding-pass images never change once uploaded
 * (they can only be deleted, which the prune at the end of a sync handles):
 * one already in the copy is not asked for again. */
const IMMUTABLE = /^\/api\/(documents\/[^/]+\/view|boarding-passes\/[^/]+\/image)(\?|$)/;

/** A sync read: the response, and whether it differs from the copy. */
interface Got {
  res: Response;
  changed: boolean;
}

/** Read `path` for the copy. When the copy already has it with an ETag, the
 * server is asked whether it changed (`If-None-Match`); a 304 hands back the
 * copy's own response, so only what changed crosses the network. */
async function fetchForSync(path: string, run: Run, cache: Cache): Promise<Got | null> {
  try {
    const cached = await cache.match(path).catch(() => undefined);
    const etag = cached?.headers.get('ETag');
    const headers: Record<string, string> = { [SYNC_HEADER]: '1' };
    if (etag) headers['If-None-Match'] = etag;
    // Low priority: what a page asks for meanwhile goes ahead of the copy.
    // No HTTP cache: the 304 must reach this code, not be resolved by the
    // browser against a copy of its own.
    const init: RequestInit & { priority?: 'low' } = {
      credentials: 'include',
      headers,
      priority: 'low',
      cache: 'no-store',
    };
    const res = await fetch(path, init);
    if (res.status === 304 && cached) return { res: cached, changed: false };
    // A 403 (shares, for a collaborator), a 404 (no cover image) or a 401
    // is simply not part of the copy; a 5xx is the server being down.
    if (res.status >= 500) run.incomplete = true;
    return res.ok ? { res, changed: true } : null;
  } catch {
    run.incomplete = true;
    return null;
  }
}

/** Keep one read in the copy (unless the account changed meanwhile). A
 * failed write is let through only when `bestEffort`: the trip itself must
 * not be skipped, or the run would go on to prune what only the old copy of
 * it still names and call the copy up to date. */
async function keep(cache: Cache, path: string, got: Got, run: Run, bestEffort = true): Promise<boolean> {
  if (run.epoch !== epoch) return false;
  if (got.changed) {
    try {
      await cache.put(path, got.res);
    } catch (e) {
      // Quota: keep going; the most-read JSON is small.
      if (!bestEffort) throw e;
    }
  }
  run.kept.add(path);
  return true;
}

async function storeAll(cache: Cache, paths: string[], run: Run): Promise<boolean> {
  let reached = false;
  // A few at a time: this runs in the background on a phone.
  for (let i = 0; i < paths.length; i += 4) {
    const batch = paths.slice(i, i + 4);
    const results = await Promise.all(
      batch.map(async (p) => {
        if (IMMUTABLE.test(p) && (await cache.match(p).catch(() => undefined))) return 'have' as const;
        return fetchForSync(p, run, cache);
      }),
    );
    for (let k = 0; k < batch.length; k++) {
      const got = results[k];
      if (got === 'have') {
        if (run.epoch !== epoch) return false;
        run.kept.add(batch[k]);
        continue;
      }
      if (!got) continue;
      reached = true;
      if (!(await keep(cache, batch[k], got, run))) return false;
    }
  }
  return reached;
}

async function syncTripInto(cache: Cache, tripId: string, run: Run): Promise<boolean> {
  const base = `/api/trips/${tripId}`;
  const tripGot = await fetchForSync(base, run, cache);
  if (!tripGot) return false;
  const trip = (await tripGot.res.clone().json()) as TripRefs;
  // A failed write here ends the run, as it always did (see keep).
  if (!(await keep(cache, base, tripGot, run, false))) return false;
  // The lists that name the documents and passes are read first: they say
  // which pages and images the rest of the trip is.
  const docsGot = await fetchForSync(`${base}/documents`, run, cache);
  const docs = docsGot ? ((await docsGot.res.clone().json()) as DocRef[]) : [];
  if (docsGot && !(await keep(cache, `${base}/documents`, docsGot, run))) return false;
  const passesGot = await fetchForSync(`${base}/boarding-passes`, run, cache);
  const passes = passesGot ? ((await passesGot.res.clone().json()) as PassRef[]) : [];
  if (passesGot && !(await keep(cache, `${base}/boarding-passes`, passesGot, run))) return false;
  const done = new Set([base, `${base}/documents`, `${base}/boarding-passes`]);
  const urls = tripUrls(tripId, trip, docs, passes).filter((u) => !done.has(u));
  await storeAll(cache, urls, run);
  if (run.epoch !== epoch) return false;
  await offlineHooks.afterTripStored(tripId);
  return run.epoch === epoch;
}

let running: Promise<void> | null = null;
let runningEpoch = 0;
let lastFull = 0;

/** Bring every trip's offline copy up to date. One run at a time. */
export function syncAll(force = false): Promise<void> {
  // A run started for the previous account stops at its epoch check without
  // writing: a forced sync asked meanwhile (the new sign-in) runs after it.
  if (running && force && runningEpoch !== epoch) return running.then(() => syncAll(true));
  if (running) return running;
  if (!hasCaches() || (typeof navigator !== 'undefined' && !navigator.onLine)) return Promise.resolve();
  if (!force && Date.now() - lastFull < MIN_FULL_SYNC_GAP_MS) return Promise.resolve();
  runningEpoch = epoch;
  running = (async () => {
    try {
      // Queued edits go first, so the copy downloaded next already has them.
      await offlineHooks.beforeSync();
      const cache = await caches.open(OFFLINE_CACHE);
      const run: Run = { kept: new Set(), incomplete: false, epoch };
      if (!(await storeAll(cache, APP_URLS, run))) return; // offline or signed out
      const list = await readOffline<{ trips: { id: string }[] }>('/api/trips');
      for (const t of list?.trips ?? []) await syncTripInto(cache, t.id, run);
      // What is no longer anywhere (a deleted trip, a removed document) goes —
      // only after a run that reached everything.
      if (run.epoch !== epoch) return;
      if (!run.incomplete) {
        for (const req of await cache.keys()) {
          const url = new URL(req.url);
          if (!run.kept.has(url.pathname + url.search)) await cache.delete(req);
        }
      }
      if (run.epoch !== epoch) return;
      lastFull = Date.now();
      writeSyncedAt(new Date().toISOString());
    } catch {
      // A failed sync leaves the previous copy in place.
    } finally {
      running = null;
    }
  })();
  return running;
}

const tripTimers = new Map<string, ReturnType<typeof setTimeout>>();

/** Re-download one trip shortly after it was written to (debounced). */
export function scheduleTripSync(tripId: string): void {
  if (!hasCaches()) return;
  const pending = tripTimers.get(tripId);
  if (pending) clearTimeout(pending);
  tripTimers.set(
    tripId,
    setTimeout(async () => {
      tripTimers.delete(tripId);
      if (typeof navigator !== 'undefined' && !navigator.onLine) return;
      try {
        const cache = await caches.open(OFFLINE_CACHE);
        const run: Run = { kept: new Set(), incomplete: false, epoch };
        // "Updated at" moves only when the trip really came down.
        if ((await syncTripInto(cache, tripId, run)) && !run.incomplete && run.epoch === epoch) {
          writeSyncedAt(new Date().toISOString());
        }
      } catch {
        // The next full sync tries again.
      }
    }, TRIP_SYNC_DELAY_MS),
  );
}

/** The trip a mutation path belongs to, if any. */
export function tripOfPath(path: string): string | null {
  const m = /^\/api\/trips\/([^/?]+)\/?/.exec(path);
  return m && m[1] !== 'invitations' ? m[1] : null;
}

interface ManifestChunk {
  file: string;
  css?: string[];
  assets?: string[];
}

let warmed = false;
let warming = false;

/** Fetch every file of this build once, so the service worker keeps it:
 * pages load their code on first visit, and a page never opened online — the
 * planner, the Today screen — would otherwise be blank offline (its code
 * answered by the app shell). Read from the build's own manifest, so a page
 * added later is covered without a list to keep. Only once a service worker
 * controls the page: without one nothing would be kept. */
export async function warmAppFiles(): Promise<void> {
  if (warmed || warming || typeof navigator === 'undefined' || !navigator.serviceWorker?.controller) return;
  warming = true;
  try {
    const res = await fetch('/asset-manifest.json', { credentials: 'same-origin' });
    if (!res.ok) return;
    const manifest = (await res.json()) as Record<string, ManifestChunk>;
    const files = new Set<string>();
    for (const chunk of Object.values(manifest)) {
      files.add(chunk.file);
      for (const f of [...(chunk.css ?? []), ...(chunk.assets ?? [])]) files.add(f);
    }
    const list = [...files].map((f) => `/${f}`);
    let missed = 0;
    for (let i = 0; i < list.length; i += 4) {
      const got = await Promise.all(list.slice(i, i + 4).map((f) => fetch(f).then((r) => r.ok, () => false)));
      missed += got.filter((ok) => !ok).length;
    }
    // Done only when every file came down; otherwise the next chance (the
    // connection coming back) tries again.
    warmed = missed === 0;
  } catch {
    // Offline or a bad answer: tried again later.
  } finally {
    warming = false;
  }
}

let started = false;
let soonTimer: ReturnType<typeof setTimeout> | null = null;
let soonForce = false;

/** Warm the app files and sync, once the screen being opened had its turn
 * (SYNC_START_DELAY_MS). Asked again meanwhile, it still runs once; forced
 * if any of the asks was. */
export function syncSoon(force: boolean): void {
  soonForce ||= force;
  if (soonTimer) return;
  soonTimer = setTimeout(() => {
    soonTimer = null;
    const f = soonForce;
    soonForce = false;
    void warmAppFiles();
    void syncAll(f);
  }, SYNC_START_DELAY_MS);
}

/** Start keeping the offline copy fresh; call once when signed in. */
export function startOfflineSync(): void {
  if (typeof window === 'undefined') return;
  // Every sign-in (the app does not remount on one): the copy was cleared
  // with the previous account, so the new one is downloaded now.
  syncSoon(true);
  if (started) return;
  started = true;
  // Ask the browser not to evict the copy under storage pressure (iOS does).
  navigator.storage?.persist?.().catch(() => {});
  // A first visit installs the worker only now; warm once it takes control.
  navigator.serviceWorker?.addEventListener?.('controllerchange', () => void warmAppFiles());
  window.addEventListener('online', () => syncSoon(true));
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') syncSoon(false);
  });
  setInterval(() => void syncAll(true), PERIODIC_SYNC_MS);
}
