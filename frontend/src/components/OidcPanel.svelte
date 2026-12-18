<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { authApi, settingsApi } from '../api/client';
  import { currentUser } from '../lib/authStore';
  import { t } from '../lib/i18n';
  import { oidcErrorKey, startOidc, type OidcHandoff } from '../lib/oidc';

  /**
   * Settings → the OpenID Connect provider: link this account to it (so its
   * sign-in button works) or unlink it, and — for the admin — whether the
   * first sign-in of someone without an account makes one. Renders nothing
   * unless the server offers the provider; never offers sign-up on a demo
   * (the backend refuses it there too).
   */
  let { demo = false, autoSignup = null }: { demo?: boolean; autoSignup?: boolean | null } =
    $props();

  let provider = $state<string | null>(null);
  let busy = $state(false);
  let message = $state<{ kind: 'success' | 'error'; text: string } | null>(null);
  let handoff = $state<OidcHandoff | null>(null);
  let signupOn = $state(false);
  let signupSaving = $state(false);

  $effect(() => {
    signupOn = autoSignup === true;
  });

  // `#/settings?oidc=linked` or `?oidc_error=<code>`: back from the provider.
  const returnHash = window.location.hash;
  const returnParams = new URLSearchParams(returnHash.split('?')[1] ?? '');
  let mounted = true;

  onMount(async () => {
    try {
      const config = await authApi.publicConfig();
      if (config?.oidc_enabled) provider = config.oidc_provider_name || 'SSO';
    } catch {
      return;
    }
    if (!mounted) return;
    if (returnParams.get('oidc') === 'linked') {
      await refreshUser(true);
      if (!mounted) return;
      message = { kind: 'success', text: $t('oidc.linked_msg', { values: { provider } }) };
    }
    const errorCode = returnParams.get('oidc_error');
    if (errorCode) message = { kind: 'error', text: $t(oidcErrorKey(errorCode)) };
    if ((returnParams.has('oidc') || errorCode) && window.location.hash === returnHash) {
      // Drop the marker so a reload does not repeat the message — unless the
      // person has already moved on to another page.
      history.replaceState(null, '', '#/settings');
    }
  });

  onDestroy(() => {
    mounted = false;
    handoff?.cancel();
  });

  /** Reload the user after a link or unlink. The change itself is known to
   * have happened, so it is applied first: a failed reload must not leave
   * the button of the previous state beside the success message. */
  async function refreshUser(linked: boolean) {
    currentUser.update((u) => (u ? { ...u, oidc_linked: linked } : u));
    try {
      currentUser.set(await authApi.me());
    } catch {
      // The page keeps the user it had, with the change applied.
    }
  }

  async function link() {
    if (busy) return;
    busy = true;
    message = null;
    try {
      handoff = await startOidc('link');
      if (!handoff) return; // the browser is on its way to the provider
      await handoff.done;
      handoff = null;
      await refreshUser(true);
      message = { kind: 'success', text: $t('oidc.linked_msg', { values: { provider } }) };
    } catch (err) {
      handoff = null;
      message = { kind: 'error', text: $t(oidcErrorKey((err as Error).message)) };
    } finally {
      busy = false;
    }
  }

  function cancelHandoff() {
    handoff?.cancel();
    handoff = null;
    busy = false;
  }

  async function unlink() {
    if (busy) return;
    busy = true;
    message = null;
    try {
      await authApi.oidcUnlink();
      await refreshUser(false);
      message = { kind: 'success', text: $t('oidc.unlinked_msg', { values: { provider } }) };
    } catch (err) {
      message = { kind: 'error', text: $t(oidcErrorKey((err as Error).message)) };
    } finally {
      busy = false;
    }
  }

  async function saveSignup() {
    signupSaving = true;
    try {
      await settingsApi.update({ oidc_auto_signup: signupOn });
    } catch (err) {
      signupOn = !signupOn;
      message = { kind: 'error', text: (err as Error).message };
    } finally {
      signupSaving = false;
    }
  }
</script>

{#if provider}
  <div class="settings-section" data-testid="oidc-panel">
    <div class="settings-section-title">{provider}</div>

    {#if message}
      <p class="oidc-msg" class:error={message.kind === 'error'}>{message.text}</p>
    {/if}

    {#if handoff}
      <div class="oidc-handoff" data-testid="oidc-handoff">
        <p>{$t('oidc.handoff_hint', { values: { provider } })}</p>
        <p class="oidc-code">{handoff.confirmCode}</p>
        <button class="btn btn-secondary btn-sm" type="button" onclick={cancelHandoff}>
          {$t('oidc.cancel')}
        </button>
      </div>
    {:else if $currentUser?.oidc_linked}
      <p class="oidc-hint">{$t('oidc.linked_hint', { values: { provider } })}</p>
      <button class="btn btn-secondary btn-sm" type="button" onclick={unlink} disabled={busy}>
        {$t('oidc.unlink', { values: { provider } })}
      </button>
    {:else}
      <p class="oidc-hint">{$t('oidc.unlinked_hint', { values: { provider } })}</p>
      <button
        class="btn btn-primary btn-sm"
        type="button"
        data-testid="oidc-link"
        onclick={link}
        disabled={busy}
      >
        {$t('oidc.link', { values: { provider } })}
      </button>
    {/if}

    {#if $currentUser?.is_admin && !demo}
      <label class="oidc-signup">
        <input
          type="checkbox"
          bind:checked={signupOn}
          onchange={saveSignup}
          disabled={signupSaving}
          data-testid="oidc-auto-signup"
        />
        <span>
          {$t('oidc.auto_signup', { values: { provider } })}
          <small>{$t('oidc.auto_signup_hint', { values: { provider } })}</small>
        </span>
      </label>
    {/if}
  </div>
{/if}

<style>
  .oidc-hint {
    font-size: 0.875rem;
    color: var(--text-secondary);
    margin: 0 0 var(--space-md);
  }

  .oidc-msg {
    font-size: 0.875rem;
    color: var(--success);
    margin: 0 0 var(--space-sm);
  }

  .oidc-msg.error {
    color: var(--danger);
  }

  .oidc-handoff {
    font-size: 0.875rem;
    color: var(--text-secondary);
  }

  .oidc-handoff p {
    margin: 0 0 var(--space-sm);
  }

  .oidc-code {
    font-size: 1.75rem;
    font-weight: 700;
    letter-spacing: 0.3em;
    color: var(--text-primary);
    font-variant-numeric: tabular-nums;
  }

  .oidc-signup {
    display: flex;
    align-items: flex-start;
    gap: var(--space-sm);
    margin-top: var(--space-lg);
    font-size: 0.875rem;
  }

  .oidc-signup input {
    width: auto;
    margin: 0.2rem 0 0;
  }

  .oidc-signup small {
    display: block;
    color: var(--text-secondary);
    margin-top: 2px;
  }
</style>
