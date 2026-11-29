import { describe, it, expect, vi, beforeEach } from 'vitest';
import { get } from 'svelte/store';
import { installFakeCaches } from './test-support/fakeCaches';
import { OFFLINE_CACHE, readOffline } from './offline';
import { clearOutbox, enqueue, flush, isQueueable, outboxNotices, pendingCount } from './outbox';

const json = (v: unknown, status = 200) =>
  new Response(JSON.stringify(v), { status, headers: { 'Content-Type': 'application/json' } });

async function seed(path: string, value: unknown) {
  await (await caches.open(OFFLINE_CACHE)).put(path, json(value));
}

describe('outbox', () => {
  beforeEach(async () => {
    installFakeCaches();
    localStorage.clear();
    clearOutbox();
    outboxNotices.set([]);
    vi.restoreAllMocks();
    await seed('/api/trips/t1/plan', { items: [{ id: 'i1', title: 'Fado', status: 'idea' }], stops: [], tasks: [] });
    await seed('/api/trips/t1/day-notes', [{ date: '2027-05-10', content: 'old' }]);
    await seed('/api/trips/t1/packing', [{ id: 'p1', text: 'Adaptor', checked: false }]);
    await seed('/api/trips/t1/expenses', []);
  });

  it('only the trip edits on the list can wait', () => {
    expect(isQueueable('PATCH', '/api/trips/t1/plan/items/i1')).toBe(true);
    expect(isQueueable('PATCH', '/api/trips/t1/day-notes/2027-05-10')).toBe(true);
    expect(isQueueable('PATCH', '/api/trips/t1/packing/p1')).toBe(true);
    expect(isQueueable('POST', '/api/trips/t1/expenses')).toBe(true);
    expect(isQueueable('DELETE', '/api/trips/t1/plan/items/i1')).toBe(false);
    expect(isQueueable('POST', '/api/trips/t1/plan/items')).toBe(false);
    expect(isQueueable('PATCH', '/api/trips/t1')).toBe(false);
  });

  it('an offline edit shows at once in the offline copy and waits', async () => {
    await enqueue('PATCH', '/api/trips/t1/plan/items/i1', { status: 'done' });
    await enqueue('PATCH', '/api/trips/t1/day-notes/2027-05-10', { content: 'new' });
    await enqueue('PATCH', '/api/trips/t1/packing/p1', { checked: true });
    const answer = (await enqueue('POST', '/api/trips/t1/expenses', {
      description: 'Taxi',
      amount: 12,
      currency: 'EUR',
    })) as { id: string };
    expect(answer.id).toMatch(/^offline-/);
    const plan = await readOffline<{ items: { status: string }[] }>('/api/trips/t1/plan');
    expect(plan?.items[0].status).toBe('done');
    expect(await readOffline('/api/trips/t1/day-notes')).toEqual([{ date: '2027-05-10', content: 'new' }]);
    expect((await readOffline<{ checked: boolean }[]>('/api/trips/t1/packing'))?.[0].checked).toBe(true);
    expect((await readOffline<{ description: string }[]>('/api/trips/t1/expenses'))?.[0].description).toBe('Taxi');
    expect(get(pendingCount)).toBe(4);
  });

  it('sent in order when back online; a change by someone else meanwhile is noticed, ours kept', async () => {
    await enqueue('PATCH', '/api/trips/t1/plan/items/i1', { status: 'done' });
    await enqueue('PATCH', '/api/trips/t1/day-notes/2027-05-10', { content: 'new' });
    const sent: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (path: string, init?: RequestInit) => {
        if (!init?.method || init.method === 'GET') {
          // The server now: someone else set the item to "booked" meanwhile.
          if (path.endsWith('/plan')) return json({ items: [{ id: 'i1', title: 'Fado', status: 'booked' }] });
          return json([{ date: '2027-05-10', content: 'old' }]);
        }
        sent.push(`${init.method} ${path} ${init.body}`);
        return json({ ok: true });
      }),
    );
    await flush();
    expect(sent).toEqual([
      'PATCH /api/trips/t1/plan/items/i1 {"status":"done"}',
      'PATCH /api/trips/t1/day-notes/2027-05-10 {"content":"new"}',
    ]);
    expect(get(pendingCount)).toBe(0);
    expect(get(outboxNotices)).toEqual([{ kind: 'conflict', label: 'Fado' }]);
  });

  it('a network error stops the run and keeps the rest; a refusal drops that edit with a notice', async () => {
    await enqueue('PATCH', '/api/trips/t1/packing/p1', { checked: true });
    await enqueue('PATCH', '/api/trips/t1/plan/items/i1', { status: 'done' });
    let calls = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_path: string, init?: RequestInit) => {
        if (!init?.method || init.method === 'GET') return json({ items: [{ id: 'i1', status: 'idea' }] });
        calls++;
        if (calls === 1) return json({ detail: 'Not found' }, 404);
        throw new TypeError('network');
      }),
    );
    await flush();
    expect(get(outboxNotices)).toEqual([{ kind: 'refused', label: 'Adaptor' }]);
    expect(get(pendingCount)).toBe(1); // the item edit waits for next time
  });
});
