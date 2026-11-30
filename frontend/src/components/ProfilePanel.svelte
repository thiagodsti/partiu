<script lang="ts">
  /**
   * Settings → Profile: the name others see and a photo (migration 0048).
   * Both show wherever the people you travel with appear — the presence
   * badges, the collaborators list, the expense pickers. Hidden controls on a
   * demo: everyone shares that account, and the backend refuses anyway.
   */
  import { get } from 'svelte/store';
  import { profileApi, type Profile } from '../api/client';
  import { currentUser } from '../lib/authStore';
  import { shrinkPhoto } from '../lib/shrinkPhoto';
  import { t } from '../lib/i18n';
  import Avatar from './Avatar.svelte';

  let { demo = false }: { demo?: boolean } = $props();

  const me = $derived($currentUser);
  let name = $state(get(currentUser)?.display_name ?? '');
  let savingName = $state(false);
  let savedName = $state(false);
  let uploading = $state(false);
  let error = $state<string | null>(null);
  let fileInput = $state<HTMLInputElement | null>(null);

  const nameChanged = $derived(name.trim() !== (me?.display_name ?? ''));

  function apply(profile: Profile) {
    const user = get(currentUser);
    if (user) currentUser.set({ ...user, ...profile });
  }

  async function saveName(event: SubmitEvent) {
    event.preventDefault();
    savingName = true;
    error = null;
    const sent = name;
    try {
      const profile = await profileApi.update({ display_name: name.trim() || null });
      apply(profile);
      // Shown as stored (trimmed) — unless it was edited again meanwhile.
      if (name === sent) name = profile.display_name ?? '';
      savedName = true;
      setTimeout(() => (savedName = false), 2000);
    } catch (err) {
      error = (err as Error).message;
    } finally {
      savingName = false;
    }
  }

  async function pickPhoto(event: Event) {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    uploading = true;
    error = null;
    try {
      apply(await profileApi.uploadAvatar(await shrinkPhoto(file), file.name || 'photo.jpg'));
    } catch (err) {
      error = $t('profile.photo_failed', { values: { error: (err as Error).message } });
    } finally {
      uploading = false;
    }
  }

  async function removePhoto() {
    uploading = true;
    error = null;
    try {
      apply(await profileApi.deleteAvatar());
    } catch (err) {
      error = (err as Error).message;
    } finally {
      uploading = false;
    }
  }
</script>

{#if me}
  <div class="settings-section" data-testid="profile">
    <div class="settings-section-title">{$t('profile.title')}</div>
    <p class="profile-intro">{$t('profile.intro')}</p>
    <div class="profile-row">
      <Avatar userId={me.id} name={me.display_name || me.username} version={me.avatar_version} size={72} />
      {#if demo}
        <p class="profile-intro">{$t('profile.demo')}</p>
      {:else}
        <div class="profile-photo-actions">
          <input
            bind:this={fileInput}
            type="file"
            accept="image/*"
            hidden
            data-testid="profile-photo-input"
            onchange={pickPhoto}
          />
          <button type="button" class="btn btn-secondary btn-sm" disabled={uploading} onclick={() => fileInput?.click()}>
            {uploading
              ? $t('profile.photo_uploading')
              : me.avatar_version
                ? $t('profile.photo_change')
                : $t('profile.photo_add')}
          </button>
          {#if me.avatar_version}
            <button type="button" class="btn btn-secondary btn-sm" disabled={uploading} onclick={removePhoto}>
              {$t('profile.photo_remove')}
            </button>
          {/if}
        </div>
      {/if}
    </div>
    {#if !demo}
      <form class="profile-name" onsubmit={saveName}>
        <label class="form-label" for="profile-name">{$t('profile.name')}</label>
        <div class="profile-name-row">
          <input
            id="profile-name"
            class="form-input"
            maxlength="60"
            bind:value={name}
            placeholder={$t('profile.name_placeholder', { values: { username: me.username } })}
          />
          <button class="btn btn-primary btn-sm" type="submit" disabled={savingName || !nameChanged}>
            {savedName ? $t('profile.saved') : $t('profile.save')}
          </button>
        </div>
      </form>
    {/if}
    {#if error}
      <p class="form-error" role="alert">{error}</p>
    {/if}
  </div>
{/if}

<style>
  .profile-intro {
    margin: 0 0 var(--space-md);
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .profile-row {
    display: flex;
    align-items: center;
    gap: var(--space-md);
    margin-bottom: var(--space-md);
  }
  .profile-row .profile-intro {
    margin: 0;
  }
  .profile-photo-actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-sm);
  }
  .profile-name-row {
    display: flex;
    gap: var(--space-sm);
    align-items: center;
  }
  .profile-name-row .form-input {
    flex: 1;
    min-width: 0;
  }
</style>
