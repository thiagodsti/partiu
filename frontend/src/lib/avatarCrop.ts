/**
 * The maths behind the photo framing window (components/AvatarCropper):
 * a square viewport of `view` pixels over a photo of natW×natH, zoomed by
 * `zoom` (1 = the photo's short side fills the square) and moved by `x`/`y`
 * (the photo's top-left corner, in viewport pixels, always ≤ 0 so the photo
 * covers the square). What leaves the page is `cropOf`: the square in the
 * photo's own pixels, which the server cuts — no canvas involved, since
 * privacy-minded browsers answer a canvas read with noise.
 */
export interface Frame {
  natW: number;
  natH: number;
  view: number;
  zoom: number;
  x: number;
  y: number;
}

export const MAX_ZOOM = 4;

export function scaleOf(f: Pick<Frame, 'natW' | 'natH' | 'view' | 'zoom'>): number {
  return (f.view / Math.min(f.natW, f.natH)) * f.zoom;
}

/** The frame with the photo pulled back to cover the square. */
export function clamp(f: Frame): Frame {
  const zoom = Math.min(MAX_ZOOM, Math.max(1, f.zoom));
  const s = scaleOf({ ...f, zoom });
  const minX = f.view - f.natW * s;
  const minY = f.view - f.natH * s;
  return { ...f, zoom, x: Math.min(0, Math.max(minX, f.x)), y: Math.min(0, Math.max(minY, f.y)) };
}

/** A photo just picked: not zoomed, centred. */
export function initialFrame(natW: number, natH: number, view: number): Frame {
  const s = scaleOf({ natW, natH, view, zoom: 1 });
  return clamp({ natW, natH, view, zoom: 1, x: (view - natW * s) / 2, y: (view - natH * s) / 2 });
}

/** Zoomed to `zoom`, keeping the middle of the square where it was. */
export function zoomTo(f: Frame, zoom: number): Frame {
  const s0 = scaleOf(f);
  const cx = (f.view / 2 - f.x) / s0;
  const cy = (f.view / 2 - f.y) / s0;
  const s1 = scaleOf({ ...f, zoom: Math.min(MAX_ZOOM, Math.max(1, zoom)) });
  return clamp({ ...f, zoom, x: f.view / 2 - cx * s1, y: f.view / 2 - cy * s1 });
}

export function moveBy(f: Frame, dx: number, dy: number): Frame {
  return clamp({ ...f, x: f.x + dx, y: f.y + dy });
}

export interface Crop {
  x: number;
  y: number;
  size: number;
}

/** The framed square in the photo's own pixels. */
export function cropOf(f: Frame): Crop {
  const s = scaleOf(f);
  return { x: Math.max(0, -f.x / s), y: Math.max(0, -f.y / s), size: f.view / s };
}
