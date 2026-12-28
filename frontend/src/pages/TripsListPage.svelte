<script lang="ts">
  import { onDestroy } from "svelte";
  import { tripsApi, syncApi, staysApi, receivedEmailsApi, type ReceivedEmail } from "../api/client";
  import { tripImageBust } from "../lib/tripImageStore";
  import type { Trip, SyncStatus, TripStay } from "../api/types";
  import { todayAt, tripDayOf } from "../lib/today";
  import { inferTripStatus, timeUntilTrip } from "../lib/utils";
  import LoadingScreen from "../components/LoadingScreen.svelte";
  import EmptyState from "../components/EmptyState.svelte";
  import TopNav from "../components/TopNav.svelte";
  import TripCard from "../components/TripCard.svelte";
  import SyncStatusBar from "../components/SyncStatusBar.svelte";
  import ReviewEmailsNotice from "../components/ReviewEmailsNotice.svelte";
  import ReceivedEmailsNotice from "../components/ReceivedEmailsNotice.svelte";
  import WelcomeCard from "../components/WelcomeCard.svelte";
  import { toasts } from "../lib/toastStore";
  import { t } from "../lib/i18n";
  import { ImageRefreshManager } from "../lib/imageRefresh.svelte";

  // ---- State ----
  let loading = $state(true);
  // Re-reads the review count whenever the trips are reloaded (after a sync).
  let reviewRefresh = $state(0);
  let error = $state<string | null>(null);
  let tripsList = $state<Trip[]>([]);
  let syncStatus = $state<SyncStatus | null>(null);
  let syncingNow = $state(false);

  let syncPollInterval: ReturnType<typeof setInterval> | null = null;

  // The welcome card (no trip yet): the address to forward to and what
  // happened to the mail sent there. Null address: forwarding is not set up,
  // and the plain empty state shows instead.
  let forwardAddress = $state<string | null>(null);
  let received = $state<ReceivedEmail[]>([]);
  // Removed from the card: a refresh begun before the removal must not
  // bring them back.
  const dismissedHere = new Set<string>();

  let receivedGeneration = 0;
  async function loadReceived() {
    // Only the latest request may update the card.
    const mine = ++receivedGeneration;
    try {
      const r = await receivedEmailsApi.list();
      if (mine !== receivedGeneration) return;
      forwardAddress = r.forward_address;
      received = r.items.filter((i) => !dismissedHere.has(i.message_id));
    } catch {
      // Keep the last answer: one failed refresh must not hide the card
      // and stop the polling that would show the first trip.
    }
  }

  // ---- Load ----
  async function load() {
    loading = true;
    error = null;
    try {
      const [data, status] = await Promise.all([
        tripsApi.list(),
        syncApi.status().catch(() => null),
      ]);
      tripsList = data?.trips ?? [];
      syncStatus = status;
      reviewRefresh += 1;
      if (tripsList.length === 0) await loadReceived();
    } catch (err) {
      error = (err as Error).message;
    } finally {
      loading = false;
    }
  }

  load();

  // ---- Sync ----
  async function syncNow() {
    syncingNow = true;
    try {
      await syncApi.now();
      toasts.show("Sync started!", "success");
      startSyncPoll();
    } catch (err) {
      toasts.show(`Sync failed: ${(err as Error).message}`, "error");
    } finally {
      syncingNow = false;
    }
  }

  function startSyncPoll() {
    stopSyncPoll();
    let polls = 0;
    syncPollInterval = setInterval(async () => {
      polls++;
      try {
        const status = await syncApi.status();
        syncStatus = status;
        if (status.status !== "running" || polls > 60) {
          stopSyncPoll();
          if (status.status === "idle") {
            const data = await tripsApi.list();
            tripsList = data?.trips ?? [];
            reviewRefresh += 1;
          }
        }
      } catch {
        stopSyncPoll();
      }
    }, 2000);
  }

  function stopSyncPoll() {
    if (syncPollInterval) {
      clearInterval(syncPollInterval);
      syncPollInterval = null;
    }
  }

  onDestroy(stopSyncPoll);

  // ---- Countdown ticker ----
  let now = $state(Date.now());
  const tickInterval = setInterval(() => { now = Date.now(); }, 60_000);
  onDestroy(() => clearInterval(tickInterval));

  // ---- Image refresh ----
  const imgRefresh = new ImageRefreshManager();

  // ---- EML upload ----
  let emlUploading = $state(false);
  let emlFileInput = $state<HTMLInputElement>();

  function openEmlPicker() {
    if (!emlFileInput) return;
    emlFileInput.value = "";
    emlFileInput.click();
  }

  async function handleEmlFiles(event: Event) {
    const input = event.target as HTMLInputElement;
    const files = Array.from(input.files ?? []);
    if (!files.length) return;

    emlUploading = true;
    try {
      const result = await syncApi.uploadEml(files);
      const stays = result.stays_created ?? 0;
      const cancelled = result.flights_cancelled ?? 0;
      if (result.flights_created === 0 && result.flights_updated === 0 && stays === 0 && cancelled === 0) {
        toasts.show($t("trips.eml_none_found"), "info");
      } else {
        // Accommodation is reported alongside the flights rather than instead
        // of them: a single upload can carry both, and an .eml holding only a
        // hotel booking would otherwise report "nothing found" over a stay it
        // had just imported.
        const parts = [];
        if (result.flights_created > 0 || result.flights_updated > 0) {
          parts.push($t("trips.eml_result", { values: { created: result.flights_created, updated: result.flights_updated } }));
        }
        if (stays > 0) parts.push($t("trips.eml_stays", { values: { count: stays } }));
        // A cancellation mail creates nothing and updates nothing, so without
        // its own clause an upload that correctly struck a flight off would
        // report "nothing found".
        if (cancelled > 0) parts.push($t("trips.eml_cancelled", { values: { count: cancelled } }));
        toasts.show(parts.join(" · "), "success");
        const data = await tripsApi.list();
        tripsList = data?.trips ?? [];
      }
    } catch (err) {
      toasts.show($t("trips.eml_error", { values: { error: (err as Error).message } }), "error");
    } finally {
      // Re-read the review count whether or not flights came out: an upload
      // that imported nothing may be exactly what landed on the review list.
      reviewRefresh += 1;
      emlUploading = false;
    }
  }

  // ---- Derived ----
  const syncRunning = $derived(syncStatus?.status === "running");
  const activeTrips = $derived(
    tripsList.filter((t) => inferTripStatus(t) !== "completed"),
  );

  // ---- Today banner ----
  // "Today" is the date where the traveller sleeps, as on the Today screen
  // (lib/today.todayAt): a phone still on home time can be a day off. So the
  // ongoing trips' stays are read whenever the list is (on load, and after an
  // import or a sync, which may have added a hotel); until they arrive, or if
  // they cannot be read (this time: an older reading is dropped), the
  // device's date stands in.
  const ongoingTrips = $derived(activeTrips.filter((tr) => inferTripStatus(tr) === "ongoing"));

  // ---- Welcome ----
  const showWelcome = $derived(!loading && !error && tripsList.length === 0 && !!forwardAddress);
  // While someone waits for their first forwarded mail, look again every
  // minute: the sync runs on a timer, and the first trip should just appear.
  $effect(() => {
    if (!showWelcome) return;
    // Stopping the timer does not stop a reading already under way: once the
    // welcome is gone (an upload imported a trip), that older answer must not
    // overwrite the list.
    let alive = true;
    const timer = setInterval(async () => {
      await loadReceived();
      // Whatever the list shows (an explanation may have been removed), the
      // first trip should appear on its own.
      const data = await tripsApi.list().catch(() => null);
      if (data && alive) tripsList = data.trips ?? [];
    }, 60_000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  });
  let bannerStays = $state<Record<string, TripStay[]>>({});
  let staysRead = 0;
  $effect(() => {
    const trips = ongoingTrips;
    const seq = ++staysRead;
    for (const trip of trips) {
      staysApi
        .list(trip.id)
        .then((stays) => {
          // A newer reading of the list has asked again; this answer is older.
          if (seq === staysRead) bannerStays = { ...bannerStays, [trip.id]: stays };
        })
        .catch(() => {
          // An older reading must not stand in: the device's date does, as on
          // the Today screen when its stays cannot be read.
          if (seq !== staysRead) return;
          const { [trip.id]: _dropped, ...rest } = bannerStays;
          bannerStays = rest;
        });
    }
  });
  function bannerDay(trip: Trip) {
    return tripDayOf(trip, todayAt(bannerStays[trip.id] ?? [], new Date(now)));
  }
</script>

<TopNav title={$t("trips.title")}>
  {#snippet actions()}
    <a href="#/trips/new" class="nav-action">{$t("trips.btn_new_trip")}</a>
  {/snippet}
</TopNav>

<div class="main-content">
  {#if loading}
    <LoadingScreen message={$t("trips.loading")} />
  {:else if error}
    <EmptyState icon="⚠️" title={$t("trips.load_error")} description={error}>
      <button class="btn btn-primary" onclick={() => load()}
        >{$t("trips.retry")}</button
      >
    </EmptyState>
  {:else}
    <!-- Hidden .eml file input -->
    <input
      bind:this={emlFileInput}
      type="file"
      accept=".eml,message/rfc822"
      multiple
      style="display:none"
      onchange={handleEmlFiles}
    />

    <!-- Sync Status Bar -->
    <SyncStatusBar {syncStatus} id="sync-status-bar">
      <button
        class="btn btn-secondary btn-sm"
        style="margin-left:auto"
        disabled={emlUploading}
        onclick={openEmlPicker}
      >
        {#if emlUploading}
          <span class="spinner"></span>
        {:else}
          {$t("trips.btn_upload_eml")}
        {/if}
      </button>
      <button
        class="btn btn-secondary btn-sm"
        disabled={syncRunning || syncingNow}
        onclick={syncNow}
      >
        {#if syncRunning || syncingNow}
          <span class="spinner"></span>
        {:else}
          {$t("trips.btn_sync")}
        {/if}
      </button>
    </SyncStatusBar>

    <ReviewEmailsNotice refresh={reviewRefresh} />
    {#if !showWelcome}
      <ReceivedEmailsNotice refresh={reviewRefresh} />
    {/if}

    <!-- Trips List -->
    {#if showWelcome && forwardAddress}
      <WelcomeCard
        address={forwardAddress}
        items={received}
        ondismiss={(id) => {
          dismissedHere.add(id);
          received = received.filter((i) => i.message_id !== id);
        }}
      />
    {:else if !loading && activeTrips.length === 0}
      <EmptyState
        title={$t("trips.empty_title")}
        description={$t("trips.empty_desc")}
      >
        <a href="#/trips/new" class="btn btn-primary"
          >{$t("trips.btn_new_trip")}</a
        >
        <a href="#/history" class="btn btn-secondary"
          >{$t("trips.view_history")}</a
        >
        <a href="#/settings" class="btn btn-secondary"
          >{$t("trips.go_settings")}</a
        >
      </EmptyState>
    {:else}
      <!-- A trip happening now opens on its day: the screen to read on the
           street, one tap from the list. -->
      {#each ongoingTrips as trip (trip.id)}
        {@const day = bannerDay(trip)}
        <a class="today-banner" href="#/trips/{trip.id}/today" data-testid="today-banner">
          <span class="today-banner-icon" aria-hidden="true">🎒</span>
          <span class="today-banner-text">
            <strong>{$t("today.banner")}</strong>
            <span>
              {trip.name}{#if day}<span data-testid="today-banner-day">
                  · {$t("today.day_of", { values: { n: day.n, total: day.total } })}</span
                >{/if}
            </span>
          </span>
          <span aria-hidden="true">→</span>
        </a>
      {/each}
      {#each activeTrips as trip (trip.id)}
        {@const status = inferTripStatus(trip)}
        {@const countdown = status === 'upcoming' && trip.start_date ? timeUntilTrip(trip.start_date, now, $t) : null}
        <TripCard
          {trip}
          {status}
          href="#/trips/{trip.id}"
          imageUrl={tripImageBust.urlFor(trip.id, $tripImageBust)}
          imgFailed={imgRefresh.imgFailed[trip.id] ?? false}
          onImageError={(e) => imgRefresh.handleError(e, trip.id)}
        >
          {#snippet badge()}
            <span class="badge badge-{status}">
              {status === "completed"
                ? $t("trips.completed")
                : status === "ongoing"
                  ? $t("trips.ongoing")
                  : $t("trips.upcoming")}
            </span>
          {/snippet}
          {#snippet footer()}
            {#if countdown}
              <span class="countdown">{countdown}</span>
            {/if}
          {/snippet}
        </TripCard>
      {/each}
    {/if}
  {/if}
</div>

<style>
  /* The one amber thing on a trip band, and the only number on it that
     changes on its own — how long until you leave. */
  .countdown {
    font-family: var(--font-display);
    font-size: 1.05rem;
    font-weight: 700;
    letter-spacing: 0.01em;
    color: var(--accent-on);
    background: var(--accent);
    border-radius: 7px;
    padding: 1px 9px;
    white-space: nowrap;
  }
  .today-banner {
    display: flex;
    align-items: center;
    gap: var(--space-sm);
    padding: var(--space-sm) var(--space-md);
    margin-bottom: var(--space-sm);
    border-radius: var(--radius-lg);
    background: var(--accent);
    color: var(--accent-on);
    text-decoration: none;
  }
  .today-banner:hover {
    text-decoration: none;
  }
  .today-banner-icon {
    font-size: 1.4rem;
  }
  .today-banner-text {
    flex: 1;
    display: flex;
    flex-direction: column;
    min-width: 0;
    font-size: 0.9rem;
  }
</style>
