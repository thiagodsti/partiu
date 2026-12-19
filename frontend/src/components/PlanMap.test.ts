import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, waitFor } from '@testing-library/svelte';
import PlanMap, { type MapCity, type MapPoint } from './PlanMap.svelte';

const { setView, flyTo, flyToBounds } = vi.hoisted(() => ({
  setView: vi.fn(),
  flyTo: vi.fn(),
  flyToBounds: vi.fn(),
}));

/** Minimal Leaflet stand-in: the assertions are about where the view goes. */
vi.mock('leaflet', () => {
  const layer = () => ({ addTo: vi.fn(function (this: unknown) { return this; }), clearLayers: vi.fn() });
  const marker = () => {
    const m = { bindTooltip: vi.fn(() => m), on: vi.fn(() => m), addTo: vi.fn(() => m) };
    return m;
  };
  return {
    map: vi.fn(() => ({ setView, flyTo, flyToBounds, invalidateSize: vi.fn(), remove: vi.fn() })),
    layerGroup: vi.fn(layer),
    tileLayer: vi.fn(() => ({ addTo: vi.fn() })),
    polyline: vi.fn(() => ({ addTo: vi.fn() })),
    marker: vi.fn(marker),
    divIcon: vi.fn(),
    latLngBounds: vi.fn((pts: unknown) => pts),
  };
});

vi.mock('../lib/mapStyle', () => ({
  OPENFREEMAP_STYLE_URL: '',
  localizeStyle: vi.fn(),
  mapLanguage: vi.fn(() => 'en'),
  supportsWebGL: () => false,
}));

vi.mock('../lib/i18n', () => ({
  locale: { subscribe: (fn: (v: string) => void) => { fn('en'); return () => {}; } },
}));

class NoopResizeObserver { observe() {} disconnect() {} }
globalThis.ResizeObserver = NoopResizeObserver as unknown as typeof ResizeObserver;

const LISBON_HOTEL: MapPoint = {
  id: 's1', kind: 'stay', title: 'B&B Lisboa', lat: 38.79, lon: -9.12, active: false,
};

describe('PlanMap view', () => {
  beforeEach(() => vi.clearAllMocks());

  it('starts on the whole world, not on one country', async () => {
    render(PlanMap, { props: { cities: [], points: [], lines: [], focus: [] } });
    await waitFor(() => expect(setView).toHaveBeenCalled());
    expect(setView).toHaveBeenCalledWith([20, 0], 2);
  });

  /* A trip with only a hotel booked has no route yet: the map stayed on its
   * starting view (China) instead of showing the hotel. */
  it('goes to the stays when the trip has no route yet', async () => {
    render(PlanMap, { props: { cities: [], points: [LISBON_HOTEL], lines: [], focus: [] } });
    await waitFor(() => expect(flyTo).toHaveBeenCalledWith([38.79, -9.12], 12, expect.anything()));
  });

  it('fits a stopover hotel and the main destination together', async () => {
    const floripa: MapPoint = {
      id: 'destination-FLN', kind: 'destination', title: 'Florianópolis (FLN)', lat: -27.67, lon: -48.55, active: false,
    };
    render(PlanMap, { props: { cities: [], points: [LISBON_HOTEL, floripa], lines: [], focus: [] } });
    await waitFor(() => expect(flyToBounds).toHaveBeenCalled());
    expect(flyToBounds.mock.calls[0][0]).toEqual([[38.79, -9.12], [-27.67, -48.55]]);
  });

  it('fits the route, not the stays, once there is one', async () => {
    const cities: MapCity[] = [
      { name: 'Lisboa', lat: 38.72, lon: -9.14, color: '#f00', order: 1, nights: 1 },
      { name: 'Florianópolis', lat: -27.6, lon: -48.55, color: '#0f0', order: 2, nights: 20 },
    ];
    render(PlanMap, { props: { cities, points: [LISBON_HOTEL], lines: [], focus: [] } });
    await waitFor(() => expect(flyToBounds).toHaveBeenCalled());
    expect(flyToBounds.mock.calls[0][0]).toEqual([[38.72, -9.14], [-27.6, -48.55]]);
    expect(flyTo).not.toHaveBeenCalled();
  });
});
