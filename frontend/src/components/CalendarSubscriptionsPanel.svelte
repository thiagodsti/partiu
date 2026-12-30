<script lang="ts">
  import { onMount } from 'svelte';
  import { calendarSubscriptionsApi as api, tripsApi } from '../api/client';
  import type { CalendarSubscription, CalendarScope, CalendarFilter, Trip } from '../api/types';
  import { t } from '../lib/i18n';
  let { demo = false }: { demo?: boolean } = $props();
  const filters: CalendarFilter[] = ['flights', 'stays', 'segments', 'car_rentals', 'plan_items', 'trip_overview'];
  const scopes: CalendarScope[] = ['all', 'owned', 'shared', 'trip'];
  let items = $state<CalendarSubscription[]>([]);
  let trips = $state<Trip[]>([]);
  let loading = $state(true), busy = $state(false), error = $state('');
  let name = $state(''), scope = $state<CalendarScope>('all'), tripId = $state('');
  let selected = $state<CalendarFilter[]>(filters.slice(0, 5));
  let editing = $state<number | null>(null), revealed = $state<{ id: number; url: string } | null>(null);
  let copyStatus = $state('');
  async function copyUrl() {
    if (!revealed) return;
    try {
      await navigator.clipboard.writeText(revealed.url);
      copyStatus = $t('calendar.copied');
    } catch {
      copyStatus = $t('calendar.copy_failed');
    }
  }
  function reset() {
    editing = null;
    name = '';
    scope = 'all';
    tripId = '';
    selected = filters.slice(0, 5);
  }

  function edit(item: CalendarSubscription) {
    editing = item.id;
    name = item.name;
    scope = item.scope;
    tripId = item.trip_id ?? '';
    selected = [...item.event_filters];
  }

  async function save(e: Event) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      const body = { name: name.trim(), scope, trip_id: scope === 'trip' ? tripId : null, event_filters: selected };
      if (editing !== null) {
        const result = await api.update(editing, body);
        items = items.map(i => i.id === result.id ? result : i);
      } else {
        const { feed_path, ...item } = await api.create(body);
        items = [item, ...items];
        revealed = { id: item.id, url: new URL(feed_path, window.location.origin).href };
        copyStatus = '';
      }
      reset();
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }

  async function rotate(item: CalendarSubscription) {
    if (!confirm($t('calendar.rotate_confirm'))) return;
    busy = true;
    error = '';
    try {
      const { feed_path, ...updated } = await api.regenerate(item.id);
      items = items.map(i => i.id === updated.id ? updated : i);
      copyStatus = '';
      revealed = { id: item.id, url: new URL(feed_path, window.location.origin).href };
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }

  async function revoke(item: CalendarSubscription) {
    if (!confirm($t('calendar.revoke_confirm'))) return;
    busy = true;
    error = '';
    try {
      await api.revoke(item.id);
      items = items.filter(i => i.id !== item.id);
      if (revealed?.id === item.id) revealed = null;
      if (editing === item.id) reset();
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      busy = false;
    }
  }

  onMount(async () => {
    try {
      const [list, result] = await Promise.all([api.list(), tripsApi.list()]);
      items = list;
      trips = result.trips;
    } catch (e) {
      error = String((e as Error).message ?? e);
    } finally {
      loading = false;
    }
  });
</script>
<div class="settings-section calendar-subscriptions-panel">
  <div class="settings-section-title">{$t('calendar.title')}</div>
  <p class="form-hint">{$t('calendar.description')}</p>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if loading}<p>{$t('calendar.loading')}</p>{:else if items.length === 0}<p>{$t('calendar.empty')}</p>{/if}
  {#each items as item (item.id)}
    <div><strong>{item.name}</strong> — {$t(`calendar.scope_${item.scope}`)}
      {#if item.scope === 'trip'}: {trips.find(trip => trip.id === item.trip_id)?.name ?? $t('calendar.unavailable')}{/if}
      <span class="form-hint"> — {item.event_filters.map(filter => $t(`calendar.filter_${filter}`)).join(', ')}</span>
      <button class="btn btn-sm" disabled={busy} onclick={() => edit(item)}>{$t('calendar.edit')}</button>
      {#if !demo}<button class="btn btn-sm" disabled={busy} onclick={() => rotate(item)}>{$t('calendar.rotate')}</button>{/if}
      <button class="btn btn-danger btn-sm" disabled={busy} onclick={() => revoke(item)}>{$t('calendar.revoke')}</button>
    </div>
  {/each}
  {#if revealed}
    <div role="status"><p>{$t('calendar.once')}</p><input aria-label={$t('calendar.url')} readonly value={revealed.url} onclick={(e) => e.currentTarget.select()} />
      <button class="btn btn-sm" onclick={copyUrl}>{$t('calendar.copy')}</button>
      <span aria-live="polite">{copyStatus}</span>
      <button class="btn btn-sm" onclick={() => { revealed = null; copyStatus = ''; }}>{$t('calendar.dismiss')}</button></div>
  {/if}
  {#if !demo || editing !== null}
    <form onsubmit={save}>
      <label class="form-label" for="calendar-name">{$t('calendar.name')}</label>
      <input class="form-input" id="calendar-name" required maxlength="100" disabled={busy} bind:value={name} />
      <label class="form-label" for="calendar-scope">{$t('calendar.scope')}</label>
      <select class="form-input" id="calendar-scope" disabled={busy} value={scope} onchange={(e) => scope = e.currentTarget.value as CalendarScope}>
        {#each scopes as option}<option value={option}>{$t(`calendar.scope_${option}`)}</option>{/each}
      </select>
      {#if scope === 'trip'}
        <label class="form-label" for="calendar-trip">{$t('calendar.trip')}</label>
      <select class="form-input" id="calendar-trip" disabled={busy} value={tripId} onchange={(e) => tripId = e.currentTarget.value} required><option value="">{$t('calendar.choose_trip')}</option>{#if tripId && !trips.some(trip => trip.id === tripId)}<option value={tripId}>{$t('calendar.unavailable')}</option>{/if}{#each trips as trip}<option value={trip.id}>{trip.name}</option>{/each}
      </select>
      {/if}
      <fieldset disabled={busy}>
        <legend>{$t('calendar.filters')}</legend>
        {#each filters as filter}<label><input type="checkbox" value={filter} bind:group={selected} /> {$t(`calendar.filter_${filter}`)}</label>
        {/each}
      </fieldset>
      <button class="btn btn-primary" disabled={busy || loading || !name.trim()} type="submit">{editing === null ? $t('calendar.create') : $t('calendar.save')}</button>
      {#if editing !== null}<button type="button" class="btn" disabled={busy} onclick={reset}>{$t('calendar.cancel')}</button>{/if}
    </form>
  {/if}
</div>
