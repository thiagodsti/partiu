import { describe, it, expect } from 'vitest';
import { clamp, cropOf, initialFrame, moveBy, zoomTo } from './avatarCrop';

describe('avatar framing', () => {
  it('a landscape photo starts centred with its height filling the square', () => {
    const f = initialFrame(1200, 800, 200);
    expect(cropOf(f)).toEqual({ x: 200, y: 0, size: 800 });
  });

  it('cannot be dragged off the square', () => {
    const f = moveBy(initialFrame(1200, 800, 200), 1000, 1000);
    expect(cropOf(f)).toEqual({ x: 0, y: 0, size: 800 });
    const g = moveBy(f, -5000, 0);
    expect(cropOf(g).x).toBeCloseTo(400);
  });

  it('zooming in keeps the middle and shrinks the square kept', () => {
    const f = zoomTo(initialFrame(1000, 1000, 200), 2);
    const c = cropOf(f);
    expect(c.size).toBeCloseTo(500);
    expect(c.x).toBeCloseTo(250);
    expect(c.y).toBeCloseTo(250);
  });

  it('zoom stays between 1 and 4', () => {
    expect(zoomTo(initialFrame(800, 800, 200), 10).zoom).toBe(4);
    expect(clamp({ ...initialFrame(800, 800, 200), zoom: 0.2 }).zoom).toBe(1);
  });
});
