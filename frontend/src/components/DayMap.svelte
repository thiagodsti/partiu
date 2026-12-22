<script lang="ts" module>
  import type { DirectionsLeg } from '../api/types';

  /** Legs already asked for, by the walk's coordinates: the page re-reads the
   * trip whenever someone changes it, and the way between the same pins has
   * not changed. Until the page reloads. */
  const asked = new Map<string, Promise<(DirectionsLeg | null)[] | null>>();

  /** For tests. */
  export function forgetDirections() {
    asked.clear();
  }
</script>

<script lang="ts">
  /**
   * A day of the Today screen on a map: the hotel woken up in, the day's
   * places numbered in order, the hotel slept in (lib/today.dayWalk).
   *
   * Without a router (ROUTING_URL, off by default) the stops are joined by
   * dashed straight lines: dashed is what says they are the order, not the way
   * (the user asked for no caption explaining it).
   * With one, each leg follows the streets — walked when short, driven when
   * not — and a list under the map gives each leg's time and distance; a leg
   * the router has no way for stays straight.
   */
  import { directionsApi } from '../api/client';
  import { currentUser } from '../lib/authStore';
  import { t, locale } from '../lib/i18n';
  import { formatKm } from '../lib/distance';
  import { formatDuration, type DayStop } from '../lib/today';
  import PlanMap, { type MapLine, type MapPoint } from './PlanMap.svelte';

  interface Props {
    walk: DayStop[];
    now: Date;
    testid?: string;
  }
  const { walk, now, testid }: Props = $props();

  const routing = $derived(!!$currentUser?.routing);
  const walkKey = $derived(walk.map((w) => `${w.lat},${w.lon}`).join(';'));

  let legs = $state<(DirectionsLeg | null)[] | null>(null);
  let legsFor = '';
  $effect(() => {
    const key = walkKey;
    const on = routing;
    if (!on || walk.length < 2) {
      // Forget the walk too, so the same one coming back asks (or reuses) again.
      legs = null;
      legsFor = '';
      return;
    }
    if (key === legsFor) return;
    legsFor = key;
    legs = null;
    let request = asked.get(key);
    if (!request) {
      request = directionsApi
        .legs(walk.map((w) => [w.lat, w.lon]))
        // No leg found at all (the router still building, or down) reads as
        // no router: straight lines and the plain hint, not a list of misses.
        .then((r) => (r.available && r.legs.some(Boolean) ? r.legs : null))
        .catch(() => null)
        .then((found) => {
          // Offline, down, still building, or some legs missing: keep what was
          // found on screen, but ask again next time rather than for good.
          if (!found || found.some((l) => !l)) asked.delete(key);
          return found;
        });
      asked.set(key, request);
    }
    request.then((found) => {
      if (legsFor !== key) return;
      legs = found;
      // A failed or partial ask is not the final answer: the same walk asks
      // again the next time the page hands it over (a refresh, a revisit).
      if (!found || found.some((l) => !l)) legsFor = '';
    });
  });

  const points = $derived<MapPoint[]>(
    walk.map((w) => ({
      id: w.key,
      kind: w.kind,
      title: w.title,
      lat: w.lat,
      lon: w.lon,
      // What is behind you is drawn small and pale; the stays stay plain.
      active: w.kind === 'item' && !(w.at && w.at.getTime() < now.getTime()),
      label: w.number ? String(w.number) : undefined,
      color: '#334155',
    })),
  );
  const lines = $derived<MapLine[]>(
    walk.slice(1).map((w, i) => {
      const leg = legs?.[i];
      return {
        id: `${walk[i].key}>${w.key}`,
        from: [walk[i].lat, walk[i].lon],
        to: [w.lat, w.lon],
        // Neutral greys: colour on this app means status, and a route is not one.
        color: leg?.mode === 'walk' ? '#334155' : '#64748b',
        dashed: !leg,
        via: leg?.coords,
      };
    }),
  );
  const focus = $derived(walk.map((w) => [w.lat, w.lon] as [number, number]));

  const label = (w: DayStop) => (w.number ? String(w.number) : '🏨');
</script>

<div class="day-map" data-testid={testid}>
  <div class="day-map-canvas">
    <PlanMap cities={[]} {points} {lines} {focus} compact pointZoom={14} />
  </div>
  {#if legs}
    <ol class="day-map-legs" data-testid="day-map-legs">
      {#each walk.slice(1) as w, i (w.key)}
        {@const leg = legs[i]}
        <li>
          <span class="leg-ends"><b class:stay={!walk[i].number}>{label(walk[i])}</b>→<b class:stay={!w.number}>{label(w)}</b></span>
          {#if leg}
            <span>{leg.mode === 'walk' ? '🚶' : '🚕'} {formatDuration(leg.duration_s)} · {formatKm(leg.distance_m / 1000, $locale ?? 'en')}</span>
          {:else}
            <span class="leg-none">{$t('today.map_no_way')}</span>
          {/if}
        </li>
      {/each}
    </ol>
  {/if}
</div>

<style>
  .day-map {
    display: flex;
    flex-direction: column;
    gap: var(--space-sm);
  }
  .day-map-canvas,
  .day-map-canvas :global(.plan-map.compact) {
    height: 260px;
  }
  .day-map-legs {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 0.85rem;
  }
  .day-map-legs li {
    display: flex;
    gap: var(--space-sm);
    align-items: center;
  }
  .leg-ends {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    width: 4.2rem;
    flex: none;
    color: var(--text-muted);
  }
  .leg-ends b {
    width: 20px;
    height: 20px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: #3b82f6;
    color: #fff;
    font-size: 0.7rem;
  }
  .leg-ends b.stay {
    background: none;
    font-size: 0.9rem;
  }
  .leg-none {
    color: var(--text-muted);
  }
</style>
