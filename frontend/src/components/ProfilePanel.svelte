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
  import type { Crop } from '../lib/avatarCrop';
  import { t } from '../lib/i18n';
  import Avatar from './Avatar.svelte';
  import AvatarCropper from './AvatarCropper.svelte';

  /** The server's own cap (profiles/service.UPLOAD_MAX_BYTES): refused here
   * first, before a phone spends the upload. */
  const PHOTO_MAX_MB = 10;

  let { demo = false }: { demo?: boolean } = $props();

  const me = $derived($currentUser);
  let name = $state(get(currentUser)?.display_name ?? '');
  let savingName = $state(false);
  let savedName = $state(false);
  let uploading = $state(false);
  let error = $state<string | null>(null);
  let fileInput = $state<HTMLInputElement | null>(null);
  let picked = $state<File | null>(null);
  let photoButton = $state<HTMLButtonElement | null>(null);
  let cropError = $state<string | null>(null);

  /** The window closed: focus back on the button that opened it. */
  function closeCropper() {
    picked = null;
    cropError = null;
    queueMicrotask(() => photoButton?.focus());
  }

  const nameChanged = $derived(name.trim() !== (me?.display_name ?? ''));

  /** Only the field the answer is about: the name save and the photo upload
   * each answer with the whole profile, and when both are on their way the
   * later answer's stale half would undo the other (a name answer arriving
   * after the photo one took the new photo off the page). */
  function apply(field: keyof Profile, profile: Profile) {
    const user = get(currentUser);
    if (user) currentUser.set({ ...user, [field]: profile[field] });
  }

  async function saveName(event: SubmitEvent) {
    event.preventDefault();
    savingName = true;
    error = null;
    const sent = name;
    try {
      const profile = await profileApi.update({ display_name: name.trim() || null });
      apply('display_name', profile);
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

  function pickPhoto(event: Event) {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    error = null;
    if (file.size > PHOTO_MAX_MB * 1024 * 1024) {
      error = $t('profile.photo_too_big', { values: { max: PHOTO_MAX_MB } });
      return;
    }
    cropError = null;
    picked = file;
  }

  async function savePhoto(crop: Crop) {
    if (!picked) return;
    uploading = true;
    cropError = null;
    try {
      apply('avatar_version', await profileApi.uploadAvatar(picked, crop));
      closeCropper();
    } catch (err) {
      // Shown in the window, which stays open with the photo framed for a retry.
      cropError = $t('profile.photo_failed', { values: { error: (err as Error).message } });
    } finally {
      uploading = false;
    }
  }

  async function removePhoto() {
    uploading = true;
    error = null;
    try {
      apply('avatar_version', await profileApi.deleteAvatar());
    } catch (err) {
      error = (err as Error).message;
    } finally {
      uploading = false;
    }
  }
</script>

{#if picked}
  <AvatarCropper file={picked} busy={uploading} error={cropError} onsave={savePhoto} oncancel={closeCropper} />
{/if}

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
          <button
            bind:this={photoButton}
            type="button"
            class="btn btn-secondary btn-sm"
            disabled={uploading}
            onclick={() => fileInput?.click()}
          >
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
            placeholder={me.username}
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
    {#if !demo}
      <p class="profile-hint">{$t('profile.photo_hint', { values: { max: PHOTO_MAX_MB } })}</p>
    {/if}
  </div>
{/if}

<style>
  .profile-intro {
    margin: 0 0 var(--space-md);
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .profile-hint {
    margin: var(--space-sm) 0 0;
    color: var(--text-muted);
    font-size: 0.8rem;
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
