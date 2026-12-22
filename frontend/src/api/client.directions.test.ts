import { describe, it, expect, vi } from 'vitest';

vi.mock('../lib/outbox', () => ({
  enqueue: vi.fn(),
  supersede: vi.fn(),
  accountGeneration: () => 1,
  isQueueable: () => false,
}));
vi.mock('../lib/offline', () => ({ scheduleTripSync: vi.fn(), tripOfPath: () => null }));

import { directionsApi, DIRECTIONS_MAX_POINTS } from './client';

describe('directionsApi.legs', () => {
  it('asks a long day in runs the server accepts, legs back in order', async () => {
    const bodies: { points: { lat: number }[] }[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit) => {
        const body = JSON.parse(init.body as string);
        bodies.push(body);
        const legs = body.points.slice(1).map((p: { lat: number }) => ({ mode: 'walk', to: p.lat }));
        return new Response(JSON.stringify({ available: true, legs }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }),
    );
    const points = Array.from({ length: 26 }, (_, i) => [i, 0] as [number, number]);
    const r = await directionsApi.legs(points);
    expect(bodies.map((b) => b.points.length)).toEqual([DIRECTIONS_MAX_POINTS, 2]);
    // The second run starts where the first ended.
    expect(bodies[1].points[0].lat).toBe(24);
    expect(r.legs).toHaveLength(25);
    expect(r.legs.map((l) => (l as unknown as { to: number }).to)).toEqual(Array.from({ length: 25 }, (_, i) => i + 1));
    vi.unstubAllGlobals();
  });

  it('one run failing keeps the other runs\' legs', async () => {
    let call = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit) => {
        const body = JSON.parse(init.body as string);
        if (call++ === 1) return new Response('{}', { status: 502 });
        const legs = body.points.slice(1).map(() => ({ mode: 'walk' }));
        return new Response(JSON.stringify({ available: true, legs }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }),
    );
    const points = Array.from({ length: 26 }, (_, i) => [i, 0] as [number, number]);
    const r = await directionsApi.legs(points);
    expect(r.available).toBe(true);
    expect(r.legs).toHaveLength(25);
    expect(r.legs.slice(0, 24).every(Boolean)).toBe(true);
    expect(r.legs[24]).toBeNull();
    vi.unstubAllGlobals();
  });
});
