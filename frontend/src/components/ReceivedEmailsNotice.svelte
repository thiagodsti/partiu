<script lang="ts">
  /* One quiet line on the trips list when a mail the user forwarded produced
   * nothing and they have not looked yet (backend/received_emails). Mail on
   * the review list is left out: ReviewEmailsNotice has its own line. */
  import { receivedEmailsApi } from '../api/client';
  import { t } from '../lib/i18n';

  interface Props {
    /** Bumped by the page after it reloads (a sync may have added emails). */
    refresh?: number;
  }
  const { refresh = 0 }: Props = $props();

  let count = $state(0);
  $effect(() => {
    void refresh;
    // Only the latest request may set the count: an older answer arriving
    // late would hide or show the line wrongly.
    let current = true;
    receivedEmailsApi
      .count()
      .then((r) => {
        if (current) count = r.count;
      })
      .catch(() => {});
    return () => {
      current = false;
    };
  });
</script>

{#if count > 0}
  <a class="received-notice" href="#/received-emails" data-testid="received-notice">
    <span class="received-notice-dot" aria-hidden="true"></span>
    <span class="received-notice-text">
      {count === 1
        ? $t('received.notice_one')
        : $t('received.notice_many', { values: { count } })}
    </span>
    <span class="received-notice-action">{$t('received.notice_action')} →</span>
  </a>
{/if}

<style>
  .received-notice {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 10px 14px;
    margin-bottom: var(--space-md);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--bg-card);
    color: var(--text-primary);
    text-decoration: none;
    font-size: 0.9rem;
  }
  .received-notice:hover {
    border-color: var(--border-strong);
    text-decoration: none;
  }
  .received-notice-dot {
    flex: none;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--warning, #f59e0b);
  }
  .received-notice-text {
    flex: 1;
    min-width: 0;
  }
  .received-notice-action {
    flex: none;
    color: var(--text-primary);
    text-decoration: underline;
    font-weight: 600;
  }
</style>
