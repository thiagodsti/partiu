<script lang="ts">
  /**
   * A person as a round badge: their photo when they have one, else the
   * initial of the name others see. Neutral — colour here is status. A photo
   * that fails to load (offline, removed meanwhile) falls back to the initial.
   */
  import { avatarUrl } from '../api/client';
  import { initialOf } from '../lib/presence';

  interface Props {
    userId: string | number;
    name: string;
    version?: string | null;
    size?: number;
  }
  const { userId, name, version = null, size = 28 }: Props = $props();

  let failed = $state<string | null>(null);
  const showPhoto = $derived(!!version && failed !== version);
</script>

<span class="avatar" style="--avatar-size:{size}px" data-testid="avatar">
  {#if showPhoto && version}
    <img src={avatarUrl(userId, version)} alt="" onerror={() => (failed = version)} />
  {:else}
    <span aria-hidden="true">{initialOf(name)}</span>
  {/if}
</span>

<style>
  .avatar {
    width: var(--avatar-size);
    height: var(--avatar-size);
    border-radius: 50%;
    display: inline-grid;
    place-items: center;
    flex: none;
    overflow: hidden;
    background: var(--bg-subtle);
    color: var(--text);
    font-family: var(--font-display);
    font-weight: 600;
    font-size: calc(var(--avatar-size) * 0.45);
    line-height: 1;
  }
  .avatar img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
</style>
