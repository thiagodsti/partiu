<script lang="ts">
  /**
   * Framing a new photo: drag it inside the round window, zoom with the
   * slider (or the wheel). Nothing is drawn to a canvas — the page hands the
   * original file and the framed square (lib/avatarCrop) to the server.
   */
  import { cropOf, initialFrame, moveBy, zoomTo, MAX_ZOOM, type Crop, type Frame } from '../lib/avatarCrop';
  import { t } from '../lib/i18n';

  interface Props {
    file: File;
    busy?: boolean;
    onsave: (crop: Crop) => void;
    oncancel: () => void;
  }
  const { file, busy = false, onsave, oncancel }: Props = $props();

  const VIEW = 260;
  let url = $state('');
  let frame = $state<Frame | null>(null);
  let failed = $state(false);
  // One object URL per file shown, released when it changes or the window closes.
  $effect(() => {
    const current = URL.createObjectURL(file);
    url = current;
    frame = null;
    failed = false;
    return () => URL.revokeObjectURL(current);
  });
  let drag: { id: number; x: number; y: number } | null = null;

  function loaded(event: Event) {
    const img = event.currentTarget as HTMLImageElement;
    if (!img.naturalWidth || !img.naturalHeight) {
      failed = true;
      return;
    }
    frame = initialFrame(img.naturalWidth, img.naturalHeight, VIEW);
  }

  function down(event: PointerEvent) {
    if (!frame) return;
    (event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId);
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY };
  }
  function move(event: PointerEvent) {
    if (!frame || !drag || drag.id !== event.pointerId) return;
    frame = moveBy(frame, event.clientX - drag.x, event.clientY - drag.y);
    drag = { id: drag.id, x: event.clientX, y: event.clientY };
  }
  function up() {
    drag = null;
  }
  function wheel(event: WheelEvent) {
    if (!frame) return;
    event.preventDefault();
    frame = zoomTo(frame, frame.zoom * (event.deltaY < 0 ? 1.1 : 1 / 1.1));
  }
  function key(event: KeyboardEvent) {
    if (event.key === 'Escape' && !busy) oncancel();
  }
  const imgStyle = $derived(
    frame
      ? `width:${frame.natW * (VIEW / Math.min(frame.natW, frame.natH)) * frame.zoom}px;transform:translate(${frame.x}px,${frame.y}px)`
      : 'visibility:hidden',
  );
</script>

<svelte:window onkeydown={key} />

<div class="cropper-backdrop">
  <div class="cropper" role="dialog" aria-modal="true" aria-label={$t('profile.crop_title')} data-testid="avatar-cropper">
    <h3 class="cropper-title">{$t('profile.crop_title')}</h3>
    {#if failed}
      <p class="form-error" role="alert">{$t('profile.crop_unreadable')}</p>
    {:else}
      <p class="cropper-hint">{$t('profile.crop_hint')}</p>
      <div
        class="cropper-view"
        style="width:{VIEW}px;height:{VIEW}px"
        role="presentation"
        onpointerdown={down}
        onpointermove={move}
        onpointerup={up}
        onpointercancel={up}
        onwheel={wheel}
      >
        <img src={url || undefined} alt="" draggable="false" style={imgStyle} onload={loaded} onerror={() => (failed = true)} />
        <div class="cropper-mask" aria-hidden="true"></div>
      </div>
      <label class="cropper-zoom">
        <span>{$t('profile.crop_zoom')}</span>
        <input
          type="range"
          min="1"
          max={MAX_ZOOM}
          step="0.01"
          value={frame?.zoom ?? 1}
          disabled={!frame}
          oninput={(e) => frame && (frame = zoomTo(frame, Number((e.currentTarget as HTMLInputElement).value)))}
        />
      </label>
    {/if}
    <div class="cropper-actions">
      <button type="button" class="btn btn-secondary btn-sm" disabled={busy} onclick={oncancel}>
        {$t('profile.crop_cancel')}
      </button>
      <button
        type="button"
        class="btn btn-primary btn-sm"
        disabled={busy || !frame || failed}
        onclick={() => frame && onsave(cropOf(frame))}
      >
        {busy ? $t('profile.photo_uploading') : $t('profile.crop_save')}
      </button>
    </div>
  </div>
</div>

<style>
  .cropper-backdrop {
    position: fixed;
    inset: 0;
    z-index: 1000;
    display: grid;
    place-items: center;
    padding: 16px;
    background: rgb(0 0 0 / 0.55);
  }
  .cropper {
    background: var(--bg);
    color: var(--text);
    border-radius: var(--radius-lg, 12px);
    padding: var(--space-lg, 20px);
    max-width: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-sm, 8px);
    box-shadow: 0 10px 40px rgb(0 0 0 / 0.35);
  }
  .cropper-title {
    margin: 0;
  }
  .cropper-hint {
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.85rem;
    text-align: center;
  }
  .cropper-view {
    position: relative;
    overflow: hidden;
    touch-action: none;
    cursor: grab;
    background: var(--bg-subtle);
    max-width: 100%;
    border-radius: 4px;
  }
  .cropper-view:active {
    cursor: grabbing;
  }
  .cropper-view img {
    position: absolute;
    top: 0;
    left: 0;
    max-width: none;
    height: auto;
    transform-origin: 0 0;
    user-select: none;
    pointer-events: none;
  }
  .cropper-mask {
    position: absolute;
    inset: 0;
    border-radius: 50%;
    box-shadow: 0 0 0 999px rgb(0 0 0 / 0.5);
    outline: 2px solid rgb(255 255 255 / 0.8);
    pointer-events: none;
  }
  .cropper-zoom {
    display: flex;
    align-items: center;
    gap: var(--space-sm, 8px);
    width: 100%;
    font-size: 0.85rem;
  }
  .cropper-zoom input {
    flex: 1;
  }
  .cropper-actions {
    display: flex;
    gap: var(--space-sm, 8px);
    justify-content: flex-end;
    width: 100%;
    margin-top: var(--space-sm, 8px);
  }
</style>
