<script lang="ts">
  /**
   * Today on a trip: the screen to open on the street.
   *
   * What comes next (with a countdown), the day in time order, where you sleep
   * tonight (with directions), and a glance at tomorrow. Read-only on purpose:
   * the planner and the trip page are where a day is edited; this is the one
   * that has to read at a glance on a phone. Built from what the trip page
   * already loads, through lib/today.ts — no endpoint of its own.
   *
   * `?date=YYYY-MM-DD` shows another day of the trip, for checking ahead.
   */
  import { onDestroy, untrack } from 'svelte';
  import { querystring } from 'svelte-spa-router';
  import { tripsApi, segmentsApi, staysApi, carRentalsApi, plannerApi, dayNotesApi } from '../api/client';
  import type { Trip, TripSegment, TripStay, TripCarRental, PlanItem, PlanStop } from '../api/types';
  import { parseDayNote } from '../lib/dayNotes';
  import { t, locale } from '../lib/i18n';
  import {
    addressLang,
    dayWalk,
    isCalendarDate,
    mapLinks,
    eventsOn,
    nextEvent,
    stayForNight,
    todayAt,
    tripDayOf,
    untilParts,
    type TodayEvent,
  } from '../lib/today';
  import TopNav from '../components/TopNav.svelte';
  import PresenceBadges from '../components/PresenceBadges.svelte';
  import { watchTrip } from '../lib/presence';
  import type { TripViewer } from '../api/client';
  import LoadingScreen from '../components/LoadingScreen.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import DayMap from '../components/DayMap.svelte';
  import DayWeather from '../components/DayWeather.svelte';
  import { currentUser } from '../lib/authStore';
  import { dayPlaces, type DayPlace, describeWeather, eventSpot, forecastFor, hourAt, spotKey, weatherSpot, type WeatherSpot } from '../lib/weather';
  import { airportsApi, type Forecast, type WeatherDay } from '../api/client';

  interface Props {
    params: { id: string };
  }
  const { params }: Props = $props();

  let trip = $state<Trip | null>(null);
  let segments = $state<TripSegment[]>([]);
  let stays = $state<TripStay[]>([]);
  let rentals = $state<TripCarRental[]>([]);
  let items = $state<PlanItem[]>([]);
  let stops = $state<PlanStop[]>([]);
  let notes = $state<Record<string, string>>({});
  let loading = $state(true);
  let error = $state<string | null>(null);
  /** Some part of the trip did not load: the day shown may be missing things,
   * which must not read as "nothing planned". */
  let partial = $state(false);
  let copied = $state(false);
  /** The stay's address shown big, for a taxi driver to read. */
  let driverCard = $state(false);

  // The clock the countdown and "done" marks follow; a minute is precise enough.
  let now = $state(new Date());
  const tick = setInterval(() => (now = new Date()), 30_000);
  onDestroy(() => clearInterval(tick));

  /** Bumped per load, so a slow answer for a trip no longer shown is dropped. */
  let loadSeq = 0;

  /** `quiet`: someone else changed the trip — re-read without the loading
   * screen, so the page does not blink under the reader. */
  async function load(quiet = false) {
    const seq = ++loadSeq;
    const id = params.id;
    const current = () => seq === loadSeq;
    if (!quiet) loading = true;
    error = null;
    partial = false;
    // Everything but the trip itself may fail on its own; it then counts as
    // empty for the page, and `partial` says so with a retry.
    const soft = <T,>(p: Promise<T>, empty: T): Promise<T> =>
      p.catch(() => {
        if (current()) partial = true;
        return empty;
      });
    try {
      const [tr, segs, sts, rts, plan, dn] = await Promise.all([
        tripsApi.get(id),
        soft(segmentsApi.list(id), [] as TripSegment[]),
        soft(staysApi.list(id), [] as TripStay[]),
        soft(carRentalsApi.list(id), [] as TripCarRental[]),
        soft(plannerApi.get(id), null),
        soft(dayNotesApi.list(id), []),
      ]);
      if (!current()) return;
      trip = tr;
      segments = segs;
      stays = sts;
      rentals = rts;
      items = plan?.items ?? [];
      stops = plan?.stops ?? [];
      notes = Object.fromEntries(dn.map((r) => [r.date, parseDayNote(r.content).note]));
    } catch (err) {
      if (current()) error = (err as Error).message;
    } finally {
      if (current()) loading = false;
    }
  }
  // Again whenever the id changes: the router keeps this page mounted when
  // only the hash's trip id does.
  $effect(() => {
    void params.id;
    untrack(() => {
      driverCard = false; // a card opened for the last trip is not this one's
      load();
    });
  });

  // Who else is on this trip. The page is read-only, so a change someone else
  // made is simply read again.
  let viewers = $state<TripViewer[]>([]);
  $effect(() => {
    const id = params.id;
    return untrack(() =>
      watchTrip(id, 'today', {
        onViewers: (v) => (viewers = v),
        onChange: () => load(true),
        // Whatever the first load read may predate the subscription; its
        // `loadSeq` drops whichever answer is older.
        onOpen: () => load(true),
      }),
    );
  });

  function addDays(iso: string, n: number): string {
    const [y, m, d] = iso.split('-').map(Number);
    return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
  }

  /** Today where the traveller is: the device's date, then read again in the
   * zone of that night's stay (a phone on home time can be a day off). */
  const asked = $derived(new URLSearchParams($querystring ?? '').get('date'));
  const today = $derived.by(() => {
    if (asked && isCalendarDate(asked)) return asked;
    return todayAt(stays, now);
  });
  const tomorrow = $derived(addDays(today, 1));

  const tripDay = $derived(trip ? tripDayOf(trip, today) : null);

  /** The city of the day: the planner's stop slept in, else the stay's. */
  const city = $derived.by(() => {
    const stop =
      stops.find((s) => s.start_date <= today && today < s.end_date) ??
      stops.find((s) => s.start_date <= today && today <= s.end_date);
    return stop?.name ?? null;
  });

  const data = $derived({
    tripId: params.id,
    flights: trip?.flights ?? [],
    segments,
    stays,
    rentals,
    items,
    labels: { gate: $t('today.gate'), seat: $t('today.seat') },
  });
  const todayEvents = $derived(eventsOn(today, data));
  const tomorrowEvents = $derived(eventsOn(tomorrow, data));
  /** Next across today and tomorrow, so the last evening still shows the
   * morning's train. */
  const next = $derived(nextEvent([...todayEvents, ...tomorrowEvents], now));
  const tonight = $derived(stayForNight(stays, today));

  /** The day's places as a walk, hotel to hotel (lib/today.dayWalk). */
  const walk = $derived(dayWalk(today, todayEvents, items, stays));
  /** Pin number per list row, so the list and the map point at each other. */
  const pinOf = $derived(new Map(walk.filter((w) => w.number).map((w) => [w.key, w.number!])));
  const tomorrowWalk = $derived(dayWalk(tomorrow, tomorrowEvents, items, stays));
  const tomorrowPinOf = $derived(new Map(tomorrowWalk.filter((w) => w.number).map((w) => [w.key, w.number!])));

  /** The weather, only when the server has a forecast service (lib/weather):
   * each day's for where it is spent — the morning's place and the night's
   * on a travel day — and beside every timed thing, the hour's where that
   * thing happens (Lisbon for the check-out, Florianópolis for the check-in).
   * One request per ~11 km cell, kept by `forecastFor`. */
  let forecasts = $state<Record<string, Forecast>>({});
  let airportSpots = $state<Record<string, WeatherSpot>>({});
  const weatherOn = $derived(!!$currentUser?.weather && !loading);
  const todayPlaces = $derived(dayPlaces(stays, stops, today));
  const tomorrowPlaces = $derived(dayPlaces(stays, stops, tomorrow));
  const todaySpot = $derived(weatherSpot(stays, stops, today));
  const tomorrowSpot = $derived(weatherSpot(stays, stops, tomorrow));

  // The airports of today's and tomorrow's flights, looked up once each.
  $effect(() => {
    if (!weatherOn) return;
    const codes = [...todayEvents, ...tomorrowEvents].map((e) => e.airport).filter((c): c is string => !!c);
    for (const code of new Set(codes)) {
      if (untrack(() => code in airportSpots)) continue;
      airportsApi
        .get(code)
        .then((a) => {
          if (a.latitude != null && a.longitude != null) {
            airportSpots = { ...airportSpots, [code]: { lat: a.latitude, lon: a.longitude } };
          }
        })
        .catch(() => {});
    }
  });

  $effect(() => {
    if (!weatherOn) return;
    const spots = [
      ...todayPlaces.map((p) => p.spot),
      ...tomorrowPlaces.map((p) => p.spot),
      // Only timed things have an hour to show.
      ...todayEvents.filter((e) => e.at).map((e) => eventSpot(e, airportSpots, todaySpot)),
      ...tomorrowEvents.filter((e) => e.at).map((e) => eventSpot(e, airportSpots, tomorrowSpot)),
    ].filter((s): s is WeatherSpot => !!s);
    for (const spot of spots) {
      const key = spotKey(spot);
      forecastFor(spot).then((answer) => {
        if (untrack(() => forecasts[key]) !== answer) forecasts = { ...forecasts, [key]: answer };
      });
    }
  });

  function dayWeather(spot: WeatherSpot, date: string): WeatherDay | undefined {
    return forecasts[spotKey(spot)]?.days.find((d) => d.date === date);
  }

  function isPast(e: TodayEvent): boolean {
    return !!e.at && e.at.getTime() < now.getTime();
  }

  function countdown(e: TodayEvent): string {
    if (!e.at) return '';
    const { h, m } = untilParts(e.at, now);
    if (h === 0 && m === 0) return $t('today.now');
    if (h === 0) return $t('today.in_m', { values: { m } });
    if (h >= 24) return $t('today.tomorrow');
    return $t('today.in_h_m', { values: { h, m } });
  }

  function longDate(iso: string): string {
    const [y, m, d] = iso.split('-').map(Number);
    return new Date(y, m - 1, d).toLocaleDateString($locale ?? 'en', {
      weekday: 'long',
      day: 'numeric',
      month: 'long',
    });
  }

  let driverButton = $state<HTMLButtonElement | null>(null);

  /** The driver card is a modal with nothing to tab to: focus goes to it,
   * stays on it, and returns to "Show the driver" when it closes. */
  function focusNode(node: HTMLElement) {
    node.focus();
    return {
      destroy() {
        driverButton?.focus();
      },
    };
  }

  function driverKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') driverCard = false;
    else if (e.key === 'Tab') e.preventDefault();
  }

  async function copyAddress(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
      setTimeout(() => (copied = false), 2000);
    } catch {
      copied = false;
    }
  }
</script>

<TopNav title={$t('today.title')} backHref="#/trips/{params.id}">
  {#snippet actions()}<PresenceBadges {viewers} />{/snippet}
</TopNav>

<!-- The hour's weather where the thing happens: a check-out in Lisbon reads
     Lisbon's, the check-in that night Florianópolis's. -->
{#snippet hourWeather(e: TodayEvent, daySpot: WeatherSpot | null)}
  {@const spot = eventSpot(e, airportSpots, daySpot)}
  {@const hour = spot ? hourAt(forecasts[spotKey(spot)]?.hours ?? [], e.at) : undefined}
  {#if hour}
    {@const look = describeWeather(hour.code)}
    <span
      class="today-hour-weather"
      data-testid="hour-weather"
      title={$t(`weather.${look.key}`)}
      aria-label={$t('weather.at_hour', { values: { what: $t(`weather.${look.key}`), temp: hour.temp_c } })}
      ><span aria-hidden="true">{look.icon}</span> {hour.temp_c}°{#if hour.rain_chance != null && hour.rain_chance >= 30}<span
          class="today-hour-rain"> 💧{hour.rain_chance}%</span
        >{/if}</span
    >
  {/if}
{/snippet}

<!-- A day's forecast; on a travel day one line per place, named. -->
{#snippet daysWeather(places: DayPlace[], date: string, testid: string)}
  {@const shown = places.map((p) => ({ name: p.name, day: dayWeather(p.spot, date) })).filter((p) => p.day)}
  {#if shown.length}
    <div class="today-weather" data-testid={testid}>
      {#each shown as p, i (i)}
        <DayWeather day={p.day!} place={places.length > 1 ? `${i ? '→ ' : ''}${p.name}` : undefined} />
      {/each}
    </div>
  {/if}
{/snippet}

<div class="main-content today-page">
  {#if loading}
    <LoadingScreen message={$t('today.loading')} />
  {:else if error || !trip}
    <EmptyState icon="⚠️" title={$t('today.error')} description={error ?? ''} />
  {:else}
    <header class="today-head">
      <p class="today-trip">{trip.name}</p>
      <h1>{longDate(today)}</h1>
      <p class="today-sub">
        {#if tripDay}{$t('today.day_of', { values: { n: tripDay.n, total: tripDay.total } })}{/if}
        {#if city}<span> · 📍 {city}</span>{/if}
      </p>
      {@render daysWeather(todayPlaces, today, 'today-weather')}
    </header>

    {#if partial}
      <p class="today-partial" role="alert" data-testid="today-partial">
        ⚠️ {$t('today.partial')}
        <button class="btn btn-secondary btn-sm" type="button" onclick={() => load()}>{$t('today.retry')}</button>
      </p>
    {/if}

    {#if !tripDay}
      <p class="today-outside">{$t('today.outside')}</p>
    {/if}

    {#if next}
      <a class="today-next" href={next.href} class:linkless={!next.href} data-testid="today-next">
        <span class="today-next-label">{$t('today.next')}</span>
        <span class="today-next-when">{next.time ? `${countdown(next)} · ${next.time}` : countdown(next)}</span>
        <span class="today-next-title">{next.title}</span>
        {#if next.detail}<span class="today-next-detail">{next.detail}</span>{/if}
      </a>
    {/if}

    <section class="today-section" aria-labelledby="today-plan">
      <h2 id="today-plan">{$t('today.plan')}</h2>
      {#if todayEvents.length}
        <ol class="today-list" data-testid="today-events">
          {#each todayEvents as e (e.key)}
            <li class:past={isPast(e)} class:next={next?.key === e.key}>
              <span class="today-time">{e.time ?? '—'}</span>
              {#if pinOf.get(e.key)}<span class="today-pin" aria-label={$t('today.map_pin', { values: { n: pinOf.get(e.key) } })}>{pinOf.get(e.key)}</span>{/if}
              <span class="today-what">
                {#if e.href}<a href={e.href}>{e.title}</a>{:else}{e.title}{/if}
                {#if e.detail}<span class="today-detail">{e.detail}</span>{/if}
              </span>
              {@render hourWeather(e, todaySpot)}
            </li>
          {/each}
        </ol>
      {:else}
        <p class="today-empty">{$t('today.nothing')}</p>
      {/if}
      {#if notes[today]}
        <p class="today-note">📝 {notes[today]}</p>
      {/if}
      <a class="today-edit" href="#/trips/{params.id}/plan">{$t('today.edit_in_planner')} →</a>
    </section>

    {#if walk.length}
      <section class="today-section" aria-labelledby="today-map" data-testid="today-map">
        <h2 id="today-map">{$t('today.map_title')}</h2>
        <DayMap {walk} {now} />
      </section>
    {/if}

    <section class="today-section" aria-labelledby="today-stay">
      <h2 id="today-stay">{$t('today.tonight')}</h2>
      {#if tonight}
        {@const links = mapLinks(tonight)}
        <div class="today-stay" data-testid="today-stay">
          <p class="today-stay-name">🛏 {tonight.place.name}</p>
          {#if tonight.place.local_address}
            <p class="today-stay-local" lang={addressLang(tonight.place.local_address, tonight.place.country_code)} data-testid="today-local-address">{tonight.place.local_address}</p>
          {/if}
          {#if tonight.place.address}<p class="today-stay-address">{tonight.place.address}</p>{/if}
          <p class="today-stay-out">
            {$t('today.checkout', { values: { date: longDate(tonight.check_out_date) } })}
          </p>
          <div class="today-stay-actions">
            {#if tonight.place.local_address || tonight.place.address}
              <button class="btn btn-primary btn-sm" type="button" data-testid="show-driver" bind:this={driverButton} onclick={() => (driverCard = true)}>
                🚕 {$t('today.show_driver')}
              </button>
            {/if}
            {#each links as l, i (l.app)}
              <a
                class="btn btn-sm"
                class:btn-primary={i === 0 && !(tonight.place.local_address || tonight.place.address)}
                class:btn-secondary={i > 0 || !!(tonight.place.local_address || tonight.place.address)}
                href={l.href}
                target="_blank"
                rel="noopener noreferrer"
                data-testid="map-{l.app}"
              >🧭 {$t(`today.map_${l.app}`)}</a>
            {/each}
            {#if tonight.place.address}
              <button class="btn btn-secondary btn-sm" type="button" onclick={() => copyAddress(tonight.place.local_address || tonight.place.address || '')}>
                {copied ? `✓ ${$t('today.copied')}` : `📋 ${$t('today.copy_address')}`}
              </button>
            {/if}
          </div>
        </div>
        {#if driverCard}
          <!-- Turned towards the driver: the address in their language as big
               as it fits, the property's name under it. A tap anywhere closes. -->
          <div
            class="driver-card"
            role="dialog"
            aria-modal="true"
            aria-label={$t('today.show_driver')}
            tabindex="-1"
            data-testid="driver-card"
            onclick={() => (driverCard = false)}
            onkeydown={driverKeydown}
            use:focusNode
          >
            <p class="driver-hint">{$t('today.driver_hint')}</p>
            <p class="driver-address" lang={addressLang(tonight.place.local_address, tonight.place.country_code)}>
              {tonight.place.local_address || tonight.place.address}
            </p>
            <p class="driver-name">{tonight.place.name}</p>
            {#if tonight.place.local_address && tonight.place.address}
              <p class="driver-latin">{tonight.place.address}</p>
            {/if}
            <span class="driver-close" aria-hidden="true">✕</span>
          </div>
        {/if}
      {:else if tripDay && today !== trip.end_date}
        <p class="today-empty">{$t('today.no_stay')}</p>
      {:else}
        <p class="today-empty">{$t('today.last_night')}</p>
      {/if}
    </section>

    {#if trip.end_date && tomorrow <= trip.end_date}
      <section class="today-section" aria-labelledby="today-tomorrow">
        <h2 id="today-tomorrow">{$t('today.tomorrow_title', { values: { date: longDate(tomorrow) } })}</h2>
        {@render daysWeather(tomorrowPlaces, tomorrow, 'tomorrow-weather')}
        {#if tomorrowEvents.length}
          <ol class="today-list compact">
            {#each tomorrowEvents as e (e.key)}
              <li>
                <span class="today-time">{e.time ?? '—'}</span>
                {#if tomorrowPinOf.get(e.key)}<span class="today-pin" aria-label={$t('today.map_pin', { values: { n: tomorrowPinOf.get(e.key) } })}>{tomorrowPinOf.get(e.key)}</span>{/if}
                <span class="today-what">
                  {e.title}
                  {#if e.detail}<span class="today-detail">{e.detail}</span>{/if}
                </span>
                {@render hourWeather(e, tomorrowSpot)}
              </li>
            {/each}
          </ol>
        {:else}
          <p class="today-empty">{$t('today.nothing')}</p>
        {/if}
        {#if tomorrowWalk.length}
          <DayMap walk={tomorrowWalk} {now} testid="tomorrow-map" />
        {/if}
      </section>
    {/if}
  {/if}
</div>

<style>
  .today-page {
    max-width: 640px;
    display: flex;
    flex-direction: column;
    gap: var(--space-md);
  }
  .today-partial {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-sm);
    margin: 0;
    padding: var(--space-sm) var(--space-md);
    border: 1px solid var(--warning);
    border-radius: var(--radius-md, 8px);
    color: var(--text-secondary);
  }
  .today-weather {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  /* Beside a timed item: the weather at that hour, quiet, never a colour. */
  .today-hour-weather {
    margin-left: auto;
    padding-left: var(--space-sm);
    white-space: nowrap;
    font-size: 0.85rem;
    color: var(--text-secondary);
  }
  .today-hour-rain {
    font-size: 0.8rem;
  }
  .today-head {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .today-head h1 {
    margin: 0;
    font-family: var(--font-display);
    font-size: 1.8rem;
    text-transform: capitalize;
  }
  .today-trip,
  .today-sub {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .today-outside {
    margin: 0;
    padding: var(--space-sm) var(--space-md);
    border: 1px dashed var(--border);
    border-radius: var(--radius-sm);
    color: var(--text-secondary);
    font-size: 0.85rem;
  }
  /* The one thing to read from across the room: the accent is worn by what is
   * happening now, as the trip list does for an ongoing trip. */
  .today-next {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: var(--space-md);
    border-radius: var(--radius-lg);
    background: var(--accent);
    color: var(--accent-on);
    text-decoration: none;
  }
  .today-next:hover {
    text-decoration: none;
  }
  .today-next.linkless {
    cursor: default;
  }
  .today-next-label {
    font-size: 0.8rem;
    opacity: 0.85;
  }
  .today-next-when {
    font-family: var(--font-display);
    font-size: 1.6rem;
    font-weight: 700;
  }
  .today-next-title {
    font-size: 1.05rem;
    font-weight: 600;
  }
  .today-next-detail {
    font-size: 0.85rem;
    opacity: 0.9;
  }
  .today-section {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    padding: var(--space-md);
    display: flex;
    flex-direction: column;
    gap: var(--space-sm);
  }
  .today-section h2 {
    margin: 0;
    font-size: 1rem;
  }
  .today-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
  }
  .today-list li {
    display: flex;
    gap: var(--space-sm);
    padding: 8px 0;
    border-top: 1px solid var(--border-light, var(--border));
  }
  .today-list li:first-child {
    border-top: none;
  }
  .today-list li.past {
    opacity: 0.5;
  }
  .today-list li.next .today-time {
    color: var(--accent-text);
    font-weight: 700;
  }
  .today-list.compact li {
    padding: 4px 0;
    font-size: 0.85rem;
  }
  .today-time {
    flex: none;
    width: 3.2rem;
    font-family: var(--font-mono);
    color: var(--text-secondary);
  }
  /* The same number as the pin on the day's map. */
  .today-pin {
    flex: none;
    align-self: flex-start;
    width: 20px;
    height: 20px;
    margin-top: 1px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--text);
    color: var(--bg);
    font-size: 0.7rem;
    font-weight: 700;
  }
  .today-list li.past .today-pin {
    background: var(--text-muted);
  }
  .today-what {
    display: flex;
    flex-direction: column;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .today-detail {
    font-size: 0.8rem;
    color: var(--text-muted);
  }
  .today-empty,
  .today-note {
    margin: 0;
    font-size: 0.85rem;
    color: var(--text-secondary);
  }
  .today-note {
    white-space: pre-wrap;
  }
  .today-edit {
    font-size: 0.85rem;
    color: var(--accent-text);
    align-self: flex-start;
  }
  .today-stay p {
    margin: 0;
  }
  .today-stay-name {
    font-weight: 600;
  }
  .today-stay-address,
  .today-stay-out {
    font-size: 0.85rem;
    color: var(--text-secondary);
  }
  .today-stay-local {
    font-size: 1.15rem;
    font-weight: 600;
  }
  /* Full screen, plain and high-contrast in either theme: read across a car. */
  .driver-card {
    position: fixed;
    inset: 0;
    z-index: 700;
    background: #fff;
    color: #111;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 16px;
    padding: 32px 24px;
    text-align: center;
  }
  .driver-card p {
    margin: 0;
  }
  .driver-hint {
    font-size: 0.85rem;
    color: #555;
  }
  .driver-address {
    font-size: clamp(2rem, 9vw, 3.5rem);
    font-weight: 700;
    line-height: 1.25;
    overflow-wrap: anywhere;
  }
  .driver-name {
    font-size: 1.3rem;
    font-weight: 600;
  }
  .driver-latin {
    font-size: 0.95rem;
    color: #444;
  }
  .driver-close {
    position: absolute;
    top: 16px;
    right: 20px;
    font-size: 1.4rem;
    color: #555;
  }
  .today-stay-actions {
    display: flex;
    gap: var(--space-sm);
    flex-wrap: wrap;
    margin-top: var(--space-sm);
  }
</style>
