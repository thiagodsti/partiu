import { describe, it, expect, vi, beforeEach } from 'vitest';

const { enqueue, scheduleTripSync } = vi.hoisted(() => ({
  enqueue: vi.fn(async () => ({ id: 'offline-1', ok: true })),
  scheduleTripSync: vi.fn(),
}));
const { supersede } = vi.hoisted(() => ({ supersede: vi.fn() }));
vi.mock('../lib/outbox', () => ({
  enqueue,
  supersede,
  accountGeneration: () => 7,
  isQueueable: (method: string, path: string) => method === 'POST' && path.endsWith('/expenses'),
}));
vi.mock('../lib/offline', () => ({
  scheduleTripSync,
  tripOfPath: (p: string) => /^\/api\/trips\/([^/]+)/.exec(p)?.[1] ?? null,
}));

import { expensesApi, plannerApi } from './client';

describe('the API client without a connection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('a trip edit that can wait is queued instead of failing', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => {
      throw new TypeError('Failed to fetch');
    }));
    const r = await expensesApi.create('t1', { description: 'Taxi', amount: 12, currency: 'EUR' });
    expect(r).toEqual({ id: 'offline-1', ok: true });
    // With the create's client_ref, so sending it twice is one expense.
    // With the create's client_ref (sending it twice is one expense) and the
    // account generation from before the request started.
    expect(enqueue).toHaveBeenCalledWith(
      'POST',
      '/api/trips/t1/expenses',
      { description: 'Taxi', amount: 12, currency: 'EUR', client_ref: expect.any(String) },
      7,
    );
  });

  it('anything else still fails offline', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => {
      throw new TypeError('Failed to fetch');
    }));
    await expect(plannerApi.deleteItem('t1', 'i1')).rejects.toThrow('Failed to fetch');
    expect(enqueue).not.toHaveBeenCalled();
  });

  it("a write that reached the server refreshes that trip's offline copy", async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 204 })));
    await plannerApi.deleteItem('t1', 'i1');
    expect(scheduleTripSync).toHaveBeenCalledWith('t1');
  });

  it('a direct write supersedes a queued older edit to the same thing', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 204 })));
    await plannerApi.updateItem('t1', 'i1', { status: 'booked' });
    // With the moment the request started: only edits queued before it are older.
    expect(supersede).toHaveBeenCalledWith('PATCH', '/api/trips/t1/plan/items/i1', { status: 'booked' }, expect.any(Number));
  });
});
