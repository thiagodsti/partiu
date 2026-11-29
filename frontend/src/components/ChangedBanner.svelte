<script lang="ts">
  /** "Barbara changed this trip · Refresh": shown when someone else's change
   * cannot be pulled in without risking what is on screen (a field being
   * typed in, a save still on its way, a page whose sections load apart). */
  import { t } from '../lib/i18n';

  interface Props {
    by: string | null;
    onrefresh: () => void;
  }
  const { by, onrefresh }: Props = $props();
</script>

<div class="changed-banner" role="status" data-testid="changed-banner">
  <span>
    {by ? $t('presence.changed_by', { values: { name: by } }) : $t('presence.changed')}
  </span>
  <button class="btn btn-secondary btn-sm" type="button" onclick={onrefresh} data-testid="changed-refresh">
    {$t('presence.refresh')}
  </button>
</div>

<style>
  .changed-banner {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-sm);
    padding: var(--space-sm) var(--space-md);
    margin-bottom: var(--space-md);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-md, 8px);
    background: var(--bg-subtle);
  }
</style>
