<script lang="ts">
  /* The mails a person sent to their Partiu address and what became of each
   * (backend/received_emails): on the welcome card and its own page. */
  import { receivedEmailsApi, type ReceivedEmail } from '../api/client';
  import { t, locale } from '../lib/i18n';
  import { explain } from '../lib/receivedEmails';

  interface Props {
    items: ReceivedEmail[];
    /** Called once a mail was removed from the list on the server. */
    ondismiss?: (messageId: string) => void;
  }
  const { items, ondismiss }: Props = $props();

  async function dismiss(messageId: string) {
    try {
      await receivedEmailsApi.dismiss([messageId]);
      ondismiss?.(messageId);
    } catch {
      // Still listed: the tap can be tried again.
    }
  }

  /** "LATAM Airlines" <info@latam.com> → LATAM Airlines; a bare address stays. */
  function who(sender: string | null): string {
    if (!sender) return '';
    const name = sender.replace(/<[^>]*>/, '').replace(/"/g, '').trim();
    return name || sender.replace(/[<>]/g, '').trim();
  }

  function when(iso: string): string {
    try {
      return new Date(iso).toLocaleString($locale ?? undefined, {
        day: 'numeric',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit',
      });
    } catch {
      return '';
    }
  }
</script>

<ul class="received-list" data-testid="received-list">
  {#each items as item (item.message_id)}
    {@const e = explain(item)}
    <li class="received-item tone-{e.tone}" data-testid="received-item">
      <span class="received-dot" aria-hidden="true"></span>
      <div class="received-body">
        <div class="received-subject">{item.subject || $t('received.no_subject')}</div>
        <div class="received-meta">{who(item.sender)} · {when(item.received_at)}</div>
        <p class="received-text">{$t(e.key, { values: e.values })}</p>
        {#if e.href && e.actionKey}
          <a class="received-action" href={e.href}
            >{$t(e.actionKey, { values: { trip: item.trip_name ?? '' } })} →</a
          >
        {/if}
      </div>
      <button
        class="received-dismiss"
        aria-label={$t('received.dismiss')}
        title={$t('received.dismiss')}
        data-testid="received-dismiss"
        onclick={() => dismiss(item.message_id)}>×</button
      >
    </li>
  {/each}
</ul>

<style>
  .received-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-sm);
  }
  .received-item {
    display: flex;
    gap: 10px;
    padding: 12px 14px;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--bg-card);
  }
  .received-dot {
    flex: none;
    width: 8px;
    height: 8px;
    margin-top: 7px;
    border-radius: 50%;
    background: var(--success, #10b981);
  }
  .tone-warn .received-dot {
    background: var(--warning, #f59e0b);
  }
  .tone-error .received-dot {
    background: var(--danger, #ef4444);
  }
  .received-body {
    flex: 1;
    min-width: 0;
  }
  .received-subject {
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .received-meta {
    font-size: 0.8rem;
    color: var(--text-secondary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .received-text {
    margin: 6px 0 0;
    font-size: 0.9rem;
  }
  .received-dismiss {
    flex: none;
    align-self: flex-start;
    width: 32px;
    height: 32px;
    margin: -6px -6px 0 0;
    border: none;
    border-radius: 50%;
    background: none;
    color: var(--text-secondary);
    font-size: 1.3rem;
    line-height: 1;
    cursor: pointer;
  }
  .received-dismiss:hover {
    background: var(--bg-subtle);
    color: var(--text-primary);
  }
  .received-action {
    display: inline-block;
    margin-top: 6px;
    font-weight: 600;
    color: var(--text-primary);
    text-decoration: underline;
  }
</style>
