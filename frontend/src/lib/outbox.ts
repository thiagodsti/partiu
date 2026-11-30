/**
 * Edits made without a connection, kept in order and sent when it comes back
 * (decided with the user on 2026-11-29: the edits a trip is lived with, and
 * the last change wins, with a notice).
 *
 * Only a short list of writes can wait (`QUEUEABLE`): an item's planner fields
 * (status, time, note…), a day's note, a packing tick, and a new expense.
 * When `_request` (api/client.ts) cannot reach the server for one of these it
 * calls `enqueue` instead of failing: the edit is stored, applied at once to
 * the offline copy the pages read (`offline.ts`), and answered as if the
 * server had taken it — so the page carries on, and re-reading shows the edit.
 * Anything else still fails offline, as before.
 *
 * `flush` sends the queue in order when the connection is back. Before an
 * edit to a planner item or a day note it reads the server's current value:
 * if someone else changed the same field meanwhile, ours is still sent (last
 * change wins) and a notice says so. A request the server refuses (the item
 * was deleted, say) is dropped with a notice; a network error stops the run
 * and keeps the rest for next time.
 */

import { get, writable } from 'svelte/store';
import { offlineHooks, readOffline, scheduleTripSync, SYNC_HEADER, writeOffline } from './offline';

const OUTBOX_KEY = 'partiu.offline.outbox';

export interface Queued {
  id: string;
  method: 'PATCH' | 'POST';
  path: string;
  body: Record<string, unknown>;
  at: string;
  /** For a PATCH, the fields' values before the edit, to spot another
   * person's change to the same field when it is sent. */
  base?: Record<string, unknown>;
  /** What the notice calls the thing edited ("Fado", "24 Mar"). */
  label?: string;
}

export interface OutboxNotice {
  kind: 'conflict' | 'refused';
  label: string;
}

type Kind = 'item' | 'note' | 'packing' | 'expense';

const QUEUEABLE: { method: string; kind: Kind; re: RegExp }[] = [
  { method: 'PATCH', kind: 'item', re: /^\/api\/trips\/([^/]+)\/plan\/items\/([^/?]+)$/ },
  { method: 'PATCH', kind: 'note', re: /^\/api\/trips\/([^/]+)\/day-notes\/(\d{4}-\d{2}-\d{2})$/ },
  { method: 'PATCH', kind: 'packing', re: /^\/api\/trips\/([^/]+)\/packing\/([^/?]+)$/ },
  { method: 'POST', kind: 'expense', re: /^\/api\/trips\/([^/]+)\/expenses$/ },
];

function match(method: string, path: string): { kind: Kind; trip: string; key: string } | null {
  for (const q of QUEUEABLE) {
    const m = q.method === method ? q.re.exec(path) : null;
    if (m) return { kind: q.kind, trip: m[1], key: m[2] ?? '' };
  }
  return null;
}

export function isQueueable(method: string, path: string): boolean {
  return match(method, path) !== null;
}

function load(): Queued[] {
  try {
    const raw = localStorage.getItem(OUTBOX_KEY);
    const list = raw ? JSON.parse(raw) : [];
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  }
}

function save(list: Queued[]): boolean {
  try {
    localStorage.setItem(OUTBOX_KEY, JSON.stringify(list));
  } catch {
    return false; // full or blocked storage
  }
  pendingCount.set(list.length);
  return true;
}

/** How many edits wait to be sent, for the banner. */
export const pendingCount = writable<number>(load().length);
/** What the last flush has to tell the traveller. */
export const outboxNotices = writable<OutboxNotice[]>([]);

const newId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`);

interface PlanCopy {
  items: { id: string; title: string }[];
}
interface NoteCopy {
  date: string;
  content: string;
}
interface PackingCopy {
  id: string;
  text: string;
}

/** Apply a waiting edit to the offline copy the pages read. Idempotent, so
 * it is also how pending edits are put back after a sync re-downloads a
 * trip (`reapplyPending`). Fills `label` and `base` on first application. */
async function applyToCopy(entry: Queued, gen: number = epoch): Promise<void> {
  const m = match(entry.method, entry.path);
  if (!m) return;
  const data = entry.body;
  const base = `/api/trips/${m.trip}`;
  if (m.kind === 'item') {
    const plan = await readOffline<PlanCopy>(`${base}/plan`);
    const item = plan?.items.find((i) => i.id === m.key) as Record<string, unknown> | undefined;
    if (!item) return;
    entry.base ??= Object.fromEntries(Object.keys(data).map((k) => [k, item[k] ?? null]));
    entry.label ??= String(item.title ?? '');
    Object.assign(item, data);
    if (gen !== epoch) return; // the account changed while reading
    await writeOffline(`${base}/plan`, plan);
  } else if (m.kind === 'note') {
    const notes = (await readOffline<NoteCopy[]>(`${base}/day-notes`)) ?? [];
    const note = notes.find((n) => n.date === m.key);
    entry.base ??= { content: note?.content ?? '' };
    entry.label ??= m.key;
    if (note) note.content = String(data.content ?? '');
    else notes.push({ date: m.key, content: String(data.content ?? '') });
    if (gen !== epoch) return;
    await writeOffline(`${base}/day-notes`, notes);
  } else if (m.kind === 'packing') {
    const list = await readOffline<PackingCopy[]>(`${base}/packing`);
    const item = list?.find((i) => i.id === m.key) as Record<string, unknown> | undefined;
    if (!item) return;
    entry.label ??= String(item.text ?? '');
    Object.assign(item, data);
    if (gen !== epoch) return;
    await writeOffline(`${base}/packing`, list);
  } else {
    // A new expense, shown under a temporary id until the trip is downloaded
    // again after it is sent.
    const temp = `offline-${entry.id}`;
    const list = (await readOffline<Record<string, unknown>[]>(`${base}/expenses`)) ?? [];
    entry.label ??= String(data.description ?? '');
    if (list.some((e) => e.id === temp)) return;
    list.push({
      id: temp,
      trip_id: m.trip,
      description: data.description,
      amount: data.amount,
      currency: data.currency,
      created_by: null,
      created_by_username: null,
      paid_by: data.paid_by ?? null,
      participants: data.participants ?? [],
      created_at: entry.at,
      updated_at: entry.at,
    });
    if (gen !== epoch) return;
    await writeOffline(`${base}/expenses`, list);
  }
}

// Edits are applied one at a time: two at once would each read the cached
// list and write it back, and the second would undo the first.
let chain: Promise<unknown> = Promise.resolve();
function serially<T>(task: () => Promise<T>): Promise<T> {
  const run = chain.then(task, task);
  chain = run.catch(() => undefined);
  return run;
}

/** Store an edit made offline, apply it to the offline copy, and give the
 * caller what the server would have answered. Throws when the edit could not
 * be kept, so the page does not show as saved what will never be sent. */
export function enqueue(method: string, path: string, body: unknown, gen: number = epoch): Promise<unknown> {
  // `gen` is the account generation when the request *started* (api/client
  // reads it before fetching): a write from before a sign-out that fails
  // after it must not join the next person's queue.
  const mine = gen;
  return serially(async () => {
    // Made before the account changed, still waiting its turn: not the next
    // person's edit to keep.
    if (mine !== epoch) throw new Error('The account changed');
    const m = match(method, path);
    if (!m) throw new Error('Not queueable');
    const entry: Queued = {
      id: newId(),
      method: method as 'PATCH' | 'POST',
      path,
      body: (body ?? {}) as Record<string, unknown>,
      at: new Date().toISOString(),
    };
    if (!save([...load(), entry])) throw new Error('This edit could not be kept offline');
    // From here the edit is kept and will be sent: a failure showing it in
    // the copy must not reach the page as a failed save (a retry would be a
    // second edit).
    try {
      await applyToCopy(entry, mine);
    } catch {
      // The next sync shows it from the server.
    }
    // `applyToCopy` filled in the label and the values before the edit.
    save(load().map((e) => (e.id === entry.id ? entry : e)));
    if (m.kind === 'expense') return { id: `offline-${entry.id}`, ok: true };
    return m.kind === 'item' ? null : { ok: true };
  });
}

/** Put the edits still waiting for a trip back onto its offline copy — a
 * sync has just replaced the copy with the server's, which does not have
 * them yet. */
export function reapplyPending(tripId: string): Promise<void> {
  const mine = epoch;
  return serially(async () => {
    for (const entry of load()) {
      if (mine !== epoch) return;
      if (match(entry.method, entry.path)?.trip === tripId) await applyToCopy(entry, mine);
    }
  });
}

/** The current account generation, read by api/client before a write. */
export function accountGeneration(): number {
  return epoch;
}

/** A write to the same thing reached the server directly: a queued edit to
 * the same fields is older, and sending it later would put an older value
 * over a newer one. "The last change wins" is the order the traveller made
 * them in, so the queued fields are dropped (and the entry when none remain). */
export function supersede(method: string, path: string, body: unknown, startedAt = Date.now()): void {
  if (method !== 'PATCH' || !match(method, path)) return;
  const fields = Object.keys((body ?? {}) as Record<string, unknown>);
  if (!fields.length) return;
  const next: Queued[] = [];
  let changed = false;
  for (const e of load()) {
    // Only edits queued before the direct write started are older: one made
    // while it was on its way is newer, and was answered as saved.
    if (e.method === 'PATCH' && e.path === path && Date.parse(e.at) < startedAt) {
      const rest = Object.fromEntries(Object.entries(e.body).filter(([k]) => !fields.includes(k)));
      changed = true;
      if (Object.keys(rest).length) next.push({ ...e, body: rest });
      continue;
    }
    next.push(e);
  }
  if (changed) save(next);
}

async function current(path: string): Promise<unknown> {
  const res = await fetch(path, { credentials: 'include', headers: { [SYNC_HEADER]: '1' } });
  return res.ok ? res.json() : null;
}

/** Whether someone else changed a field we are about to overwrite. */
async function changedMeanwhile(entry: Queued): Promise<boolean> {
  const m = match(entry.method, entry.path);
  if (!m || !entry.base) return false;
  const base = `/api/trips/${m.trip}`;
  if (m.kind === 'item') {
    const plan = (await current(`${base}/plan`)) as PlanCopy | null;
    const now = plan?.items.find((i) => i.id === m.key) as Record<string, unknown> | undefined;
    if (!now) return false;
    return Object.keys(entry.body).some(
      (k) => (now[k] ?? null) !== (entry.base?.[k] ?? null) && (now[k] ?? null) !== (entry.body[k] ?? null),
    );
  }
  if (m.kind === 'note') {
    const notes = ((await current(`${base}/day-notes`)) as NoteCopy[] | null) ?? [];
    const now = notes.find((n) => n.date === m.key)?.content ?? '';
    return now !== entry.base.content && now !== entry.body.content;
  }
  return false;
}

let flushing: Promise<void> | null = null;

/** Send what waits, in order. One run at a time. */
export function flush(): Promise<void> {
  if (flushing) return flushing;
  if (typeof navigator !== 'undefined' && !navigator.onLine) return Promise.resolve();
  const mine = epoch;
  flushing = (async () => {
    // Yield first: with nothing awaited, an empty queue would finish before
    // `flushing` is assigned, and the guard would never be released.
    await null;
    const notices: OutboxNotice[] = [];
    const trips = new Set<string>();
    try {
      for (const entry of load()) {
        // The account changed (or the entry was dropped) since this run
        // began: what it read is not this session's to send.
        if (mine !== epoch || !load().some((e) => e.id === entry.id)) return;
        let conflict = false;
        try {
          conflict = await changedMeanwhile(entry);
        } catch {
          return; // the network went again: keep the rest
        }
        if (mine !== epoch) return;
        // Superseded by a direct write while the check above was out.
        const fresh = load().find((e) => e.id === entry.id);
        if (!fresh) continue;
        entry.body = fresh.body;
        let res: Response;
        try {
          res = await fetch(entry.path, {
            method: entry.method,
            credentials: 'include',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(entry.body),
          });
        } catch {
          return;
        }
        if (res.status >= 500) return; // the server is down: try again later
        if (res.status === 401) return; // signed out: the edit waits for a sign-in
        if (!res.ok) notices.push({ kind: 'refused', label: entry.label ?? '' });
        else if (conflict) notices.push({ kind: 'conflict', label: entry.label ?? '' });
        const trip = match(entry.method, entry.path)?.trip;
        if (trip) trips.add(trip);
        save(load().filter((e) => e.id !== entry.id));
      }
    } finally {
      if (mine === epoch) for (const t of trips) scheduleTripSync(t);
      // Only this account's notices: a label from before a sign-out must not
      // be shown to the next person.
      if (notices.length && mine === epoch) outboxNotices.set([...get(outboxNotices), ...notices]);
      flushing = null;
    }
  })();
  return flushing;
}

/** Bumped when the account changes, so a run already under way stops. */
let epoch = 0;

/** Drop everything waiting (the account changed on this device). */
export function clearOutbox(): void {
  epoch++;
  save([]);
}

let started = false;

/** Send the queue now and whenever the connection comes back. */
export function startOutbox(): void {
  if (started || typeof window === 'undefined') return;
  started = true;
  void flush();
  window.addEventListener('online', () => void flush());
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') void flush();
  });
  setInterval(() => {
    if (get(pendingCount) > 0) void flush();
  }, 60_000);
}

// The offline copy waits for the queue before it syncs, and puts pending edits
// back on a trip it has just re-downloaded.
offlineHooks.beforeSync = () => flush();
offlineHooks.afterTripStored = (tripId) => reapplyPending(tripId);
