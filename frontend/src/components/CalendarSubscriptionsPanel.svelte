<script lang="ts">
  import { onMount } from 'svelte';
  import { calendarSubscriptionsApi as api, tripsApi } from '../api/client';
  import type { CalendarSubscription, CalendarScope, CalendarFilter, Trip } from '../api/types';
  import { t } from '../lib/i18n';
  let { demo = false }: { demo?: boolean } = $props();
  const filters: CalendarFilter[] = ['flights', 'stays', 'stay_banners', 'segments', 'car_rentals', 'booked_items', 'completed_items', 'trip_overview'];
  const defaultFilters: CalendarFilter[] = filters.filter(filter => filter !== 'stay_banners');
  const scopes: CalendarScope[] = ['all', 'owned', 'shared', 'trip'];
  let items = $state<CalendarSubscription[]>([]);
  let trips = $state<Trip[]>([]);
  let loading = $state(true), busy = $state(false), error = $state('');
  let name = $state(''), scope = $state<CalendarScope>('all'), tripId = $state('');
  let selected = $state<CalendarFilter[]>([...defaultFilters]);
  let editing = $state<number | null>(null), revealed = $state<{ id: number; name: string; url: string } | null>(null);
  let copyStatus = $state('');
  async function copyUrl() {
    if (!revealed) return;
    const target = revealed;
    try {
      await navigator.clipboard.writeText(target.url);
      if (revealed?.id === target.id && revealed.url === target.url) copyStatus = $t('calendar.copied');
    } catch {
      if (revealed?.id === target.id && revealed.url === target.url) copyStatus = $t('calendar.copy_failed');
    }
  }
  function reset() {
    editing = null;
    name = '';
    scope = 'all';
    tripId = '';
    selected = [...defaultFilters];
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
        revealed = { id: item.id, name: item.name, url: new URL(feed_path, window.location.origin).href };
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
      revealed = { id: item.id, name: updated.name, url: new URL(feed_path, window.location.origin).href };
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

  onMount(() => {
    void api.list().then(list => { items = list; }).catch(e => {
      error = String((e as Error).message ?? e);
    }).finally(() => { loading = false; });
    void tripsApi.list().then(result => { trips = result.trips; }).catch(() => {
      // Trip names are supplementary; unavailable names are shown per subscription.
    });
  });
</script>
<div class="settings-section calendar-subscriptions-panel">
  <div class="settings-section-title">{$t('calendar.title')}</div>
  <p class="form-hint">{$t('calendar.description')}</p>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if loading}<p>{$t('calendar.loading')}</p>{:else if !error && items.length === 0}<p>{$t('calendar.empty')}</p>{/if}
  {#each items as item (item.id)}
    <div class="calendar-subscription-row"><div><strong>{item.name}</strong> — {$t(`calendar.scope_${item.scope}`)}
      {#if item.scope === 'trip'}: {trips.find(trip => trip.id === item.trip_id)?.name ?? $t('calendar.unavailable')}{/if}
      <div class="form-hint">{item.event_filters.map(filter => $t(`calendar.filter_${filter}`)).join(', ')}</div></div>
      <div class="calendar-subscription-actions">
      <button class="btn btn-sm" disabled={busy} onclick={() => edit(item)}>{$t('calendar.edit')}</button>
      {#if !demo}<button class="btn btn-sm" disabled={busy} onclick={() => rotate(item)}>{$t('calendar.rotate')}</button>{/if}
      <button class="btn btn-danger btn-sm" disabled={busy} onclick={() => revoke(item)}>{$t('calendar.revoke')}</button>
      </div>
    </div>
  {/each}
  {#if revealed}
    {@const revealedName = items.find(item => item.id === revealed?.id)?.name ?? revealed?.name ?? ''}
    <div class="calendar-subscription-revealed" role="status">
      <p>
        <strong>{revealedName}</strong>
        — {$t('calendar.once')}
      </p>
      <div class="calendar-subscription-actions">
        <input
          class="form-input"
          aria-label={$t('calendar.url')}
          readonly
          value={revealed.url}
          onclick={(e) => e.currentTarget.select()}
        />
        <button class="btn btn-sm" onclick={copyUrl}>{$t('calendar.copy')}</button>
        <span aria-live="polite">{copyStatus}</span>
        <button class="btn btn-sm" onclick={() => { revealed = null; copyStatus = ''; }}>
          {$t('calendar.dismiss')}
        </button>
      </div>
    </div>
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
      <select
        class="form-input"
        id="calendar-trip"
        disabled={busy}
        value={tripId}
        onchange={(e) => tripId = e.currentTarget.value}
        required
      >
        <option value="">{$t('calendar.choose_trip')}</option>
        {#if tripId && !trips.some(trip => trip.id === tripId)}
          <option value={tripId}>{$t('calendar.unavailable')}</option>
        {/if}
        {#each trips as trip}
          <option value={trip.id}>{trip.name}</option>
        {/each}
      </select>
      {/if}
      <fieldset disabled={busy}>
        <legend>{$t('calendar.filters')}</legend>
        {#each filters as filter}
          <label>
            <input type="checkbox" value={filter} bind:group={selected} />
            {$t(`calendar.filter_${filter}`)}
          </label>
        {/each}
      </fieldset>
      <p class="form-hint">{$t('calendar.completed_items_hint')}</p>
      <button class="btn btn-primary" disabled={busy || loading || !name.trim()} type="submit">{editing === null ? $t('calendar.create') : $t('calendar.save')}</button>
      {#if editing !== null}<button type="button" class="btn" disabled={busy} onclick={reset}>{$t('calendar.cancel')}</button>{/if}
    </form>
  {/if}
</div>

<style>
  .calendar-subscription-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem; padding: 0.9rem 0; border-bottom: 1px solid var(--border, #ddd); }
  .calendar-subscription-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 0.5rem; }
  .calendar-subscription-revealed { margin: 1rem 0; padding: 1rem; border: 1px solid var(--border, #ddd); border-radius: 0.5rem; }
  .calendar-subscription-revealed input { min-width: 0; flex: 1; }
  form { display: grid; gap: 0.5rem; margin-top: 1rem; }
  fieldset { display: flex; flex-wrap: wrap; gap: 0.75rem 1rem; margin-top: 0.5rem; }
  @media (max-width: 600px) { .calendar-subscription-row { flex-direction: column; } }
</style>
