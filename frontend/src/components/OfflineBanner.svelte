<script lang="ts">
  /**
   * The connection's state, when it matters: offline (with how fresh the
   * offline copy is), and edits made offline still waiting to be sent.
   */
  import { isOnline } from '../lib/onlineStore';
  import { offlineSyncedAt } from '../lib/offline';
  import { pendingCount } from '../lib/outbox';
  import { t, locale } from '../lib/i18n';

  function when(iso: string | null): string {
    if (!iso) return '';
    const d = new Date(iso);
    const sameDay = d.toDateString() === new Date().toDateString();
    return d.toLocaleString($locale ?? 'en', sameDay
      ? { hour: '2-digit', minute: '2-digit' }
      : { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  }
</script>

{#if !$isOnline}
  <div class="offline-banner" role="status" aria-live="polite" data-testid="offline-banner">
    <span class="offline-icon">⚡</span>
    <span>
      {$offlineSyncedAt
        ? $t('offline.banner_since', { values: { when: when($offlineSyncedAt) } })
        : $t('offline.banner')}
      {#if $pendingCount}· {$t('offline.pending', { values: { n: $pendingCount } })}{/if}
    </span>
  </div>
{:else if $pendingCount}
  <div class="offline-banner sending" role="status" aria-live="polite" data-testid="offline-sending">
    <span>{$t('offline.sending', { values: { n: $pendingCount } })}</span>
  </div>
{/if}

<style>
  .offline-banner {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 0.5rem;
    padding: 0.4rem var(--space-lg, 1rem);
    /* One of the few places colour is the message: offline is a status, and
       amber is what the palette reserves for "something needs attention". */
    background: var(--warning);
    color: var(--accent-on);
    font-size: 0.8125rem;
    text-align: center;
    position: sticky;
    top: 0;
    z-index: 101;
  }
  .offline-banner.sending {
    background: var(--bg-subtle);
    color: var(--text-secondary);
  }

  .offline-icon {
    font-size: 0.875rem;
    line-height: 1;
  }
</style>
