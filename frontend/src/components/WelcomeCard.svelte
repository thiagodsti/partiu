<script lang="ts">
  /* The trips list of someone with no trip yet: how trips get in (forward the
   * purchase confirmation to their own address), and what happened to the
   * mail they already sent. Shown only when forwarding works for them
   * (`forward_address` from /api/received-emails). */
  import { receivedEmailsApi, type ReceivedEmail } from '../api/client';
  import { t } from '../lib/i18n';
  import ReceivedEmailsList from './ReceivedEmailsList.svelte';

  interface Props {
    address: string;
    items: ReceivedEmail[];
    ondismiss?: (messageId: string) => void;
  }
  const { address, items, ondismiss }: Props = $props();

  let copied = $state(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(address);
      copied = true;
      setTimeout(() => (copied = false), 2000);
    } catch {
      // No clipboard (insecure context): the address stays selectable.
    }
  }

  // The list is on screen: nothing here is news any more.
  $effect(() => {
    const unseen = items.filter((i) => !i.seen).map((i) => i.message_id);
    if (unseen.length) receivedEmailsApi.seen(unseen).catch(() => {});
  });
</script>

<section class="welcome" data-testid="welcome-card">
  <h2 class="welcome-title">{$t('welcome.title')}</h2>
  <p class="welcome-intro">{$t('welcome.intro')}</p>

  <ol class="welcome-steps">
    <li>
      <div class="step-title">{$t('welcome.step1_title')}</div>
      <div class="welcome-address">
        <code data-testid="welcome-address">{address}</code>
        <button class="btn btn-secondary btn-sm" onclick={copy}>
          {copied ? $t('welcome.copied') : $t('welcome.copy')}
        </button>
      </div>
      <div class="step-text">{$t('welcome.step1_text')}</div>
    </li>
    <li>
      <div class="step-title">{$t('welcome.step2_title')}</div>
      <div class="step-text">{$t('welcome.step2_text')}</div>
    </li>
    <li>
      <div class="step-title">{$t('welcome.step3_title')}</div>
      <div class="step-text">{$t('welcome.step3_text')}</div>
    </li>
  </ol>

  <p class="welcome-privacy">🔒 {$t('welcome.privacy')}</p>

  <div class="welcome-actions">
    <a href="#/trips/new" class="btn btn-secondary">{$t('welcome.manual')}</a>
  </div>

  <h3 class="welcome-received-title">{$t('received.title')}</h3>
  {#if items.length}
    <ReceivedEmailsList {items} {ondismiss} />
  {:else}
    <p class="step-text" data-testid="welcome-none">{$t('welcome.none_yet')}</p>
  {/if}
</section>

<style>
  .welcome {
    padding: var(--space-lg, 20px);
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--bg-card);
  }
  .welcome-title {
    margin: 0 0 6px;
    font-size: 1.25rem;
  }
  .welcome-intro {
    margin: 0 0 var(--space-md);
    color: var(--text-secondary);
  }
  .welcome-steps {
    margin: 0;
    padding-left: 1.4em;
    display: flex;
    flex-direction: column;
    gap: var(--space-md);
  }
  .step-title {
    font-weight: 600;
  }
  .step-text {
    font-size: 0.9rem;
    color: var(--text-secondary);
    margin-top: 4px;
  }
  .welcome-address {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-sm);
    margin-top: 6px;
  }
  .welcome-address code {
    font-size: 1rem;
    padding: 6px 10px;
    border-radius: var(--radius-md, 8px);
    background: var(--bg-subtle);
    user-select: all;
    word-break: break-all;
  }
  .welcome-privacy {
    margin: var(--space-md) 0;
    font-size: 0.85rem;
    color: var(--text-secondary);
  }
  .welcome-actions {
    display: flex;
    gap: var(--space-sm);
    flex-wrap: wrap;
  }
  .welcome-received-title {
    margin: var(--space-lg, 20px) 0 var(--space-sm);
    font-size: 1rem;
  }
</style>
