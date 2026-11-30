<script lang="ts">
  /**
   * Who else has this trip open right now: one round badge per person with
   * their photo or initial ("T", "B"), the name and page in its tooltip and in the
   * accessible label. Neutral on purpose — colour in this design is status,
   * and someone looking at the trip is not a status. Renders nothing when
   * you are alone.
   */
  import type { TripViewer } from '../api/client';
  import Avatar from './Avatar.svelte';
  import { t } from '../lib/i18n';

  interface Props {
    viewers: TripViewer[];
  }
  const { viewers }: Props = $props();

  function label(v: TripViewer): string {
    return $t('presence.viewing', { values: { name: v.display_name || v.username, page: $t(`presence.page_${v.page}`) } });
  }
</script>

{#if viewers.length}
  <ul class="presence" data-testid="presence" aria-label={$t('presence.here')}>
    {#each viewers as v (v.user_id)}
      <li class="presence-badge" title={label(v)} aria-label={label(v)} data-testid="presence-badge">
        <Avatar userId={v.user_id} name={v.display_name || v.username} version={v.avatar_version} size={24} />
      </li>
    {/each}
  </ul>
{/if}

<style>
  .presence {
    display: flex;
    align-items: center;
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .presence-badge {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    overflow: hidden;
    background: var(--bg-subtle);
    border: 2px solid var(--bg);
    box-shadow: 0 0 0 1px var(--border-strong);
    color: var(--text);
    font-family: var(--font-display);
    font-weight: 600;
    font-size: 0.85rem;
    line-height: 1;
    cursor: default;
  }
  .presence-badge + .presence-badge {
    margin-left: -6px;
  }
</style>
