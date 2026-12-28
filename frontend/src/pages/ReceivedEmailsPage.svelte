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

  let loading = $state(true);
  let loadError = $state('');
  let items = $state<ReceivedEmail[]>([]);
  let address = $state<string | null>(null);

  async function load() {
    try {
      const r = await receivedEmailsApi.list();
      items = r.items;
      address = r.forward_address;
      if (items.some((i) => !i.seen)) receivedEmailsApi.seen().catch(() => {});
    } catch (err) {
      loadError = (err as Error).message;
    } finally {
      loading = false;
    }
  }
  load();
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
      <ReceivedEmailsList {items} />
    {:else}
      <EmptyState icon="✉️" title={$t('received.empty_title')} description={$t('welcome.none_yet')} />
    {/if}
  {/if}
</div>

<style>
  .received-intro {
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .received-intro code {
    word-break: break-all;
  }
</style>
