<script lang="ts">
  /* Every mail the user sent to their Partiu address in the last 90 days and
   * what became of it (backend/received_emails). Opening it marks them seen,
   * which clears the line on the trips list. */
  import { receivedEmailsApi, type ReceivedEmail } from '../api/client';
  import TopNav from '../components/TopNav.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import LoadingScreen from '../components/LoadingScreen.svelte';
  import ReceivedEmailsList from '../components/ReceivedEmailsList.svelte';
  import { t } from '../lib/i18n';
  import { toasts } from '../lib/toastStore';

  let loading = $state(true);
  let loadError = $state('');
  let items = $state<ReceivedEmail[]>([]);
  let address = $state<string | null>(null);
  // Removed here: a refresh that started before the removal must not bring
  // them back.
  const gone = new Set<string>();
  // Cleared when the page goes away: a late answer must not mark anything seen.
  let alive = true;

  function show(list: ReceivedEmail[]) {
    if (!alive) return;
    loadError = '';
    items = list.filter((i) => !gone.has(i.message_id));
    // On screen, so seen: the trips-list line must not count them.
    const unseen = items.filter((i) => !i.seen).map((i) => i.message_id);
    if (unseen.length) receivedEmailsApi.seen(unseen).catch(() => {});
  }

  // Only the latest request may update the page: a slow one finishing after
  // a newer one would bring back a stale list.
  let generation = 0;
  async function load() {
    const mine = ++generation;
    try {
      const r = await receivedEmailsApi.list();
      if (mine !== generation) return;
      address = r.forward_address;
      show(r.items);
    } catch (err) {
      // A failed refresh keeps what is shown; only a first load shows the error.
      if (mine === generation && !items.length) loadError = (err as Error).message;
    } finally {
      if (mine === generation) loading = false;
    }
  }
  load();

  // A mail forwarded while the page is open shows up without a reload.
  $effect(() => {
    const timer = setInterval(load, 60_000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  });

  let clearing = $state(false);
  async function clearAll() {
    clearing = true;
    // What the server removes is what was on screen when the tap happened.
    const shown = items.map((i) => i.message_id);
    try {
      await receivedEmailsApi.dismiss(shown);
      for (const id of shown) gone.add(id);
      items = items.filter((i) => !gone.has(i.message_id));
    } catch {
      // Nothing removed: the list stays as it was, and the button can be tapped again.
      toasts.show($t('received.clear_error'), 'error');
    } finally {
      clearing = false;
    }
  }
</script>

<TopNav title={$t('received.title')} backHref="#/trips" />

<div class="main-content received-page">
  {#if loading}
    <LoadingScreen message="" />
  {:else if loadError}
    <EmptyState icon="⚠️" title={$t('received.load_error')} description={loadError} />
  {:else}
    {#if address}
      <p class="received-intro">
        {$t('received.intro')} <code>{address}</code>
      </p>
    {/if}
    {#if items.length}
      <ReceivedEmailsList
        {items}
        ondismiss={(id) => {
          gone.add(id);
          items = items.filter((i) => i.message_id !== id);
        }}
      />
      <button
        class="btn btn-secondary btn-sm received-clear"
        data-testid="received-clear"
        disabled={clearing}
        onclick={clearAll}>{$t('received.clear_all')}</button
      >
    {:else}
      <EmptyState icon="✉️" title={$t('received.empty_title')} description={$t('received.empty_desc')} />
    {/if}
  {/if}
</div>

<style>
  .received-intro {
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .received-clear {
    margin-top: var(--space-md);
  }
  .received-intro code {
    word-break: break-all;
  }
</style>
