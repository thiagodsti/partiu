import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, fireEvent, waitFor } from '@testing-library/svelte';
import PlaceInput from './PlaceInput.svelte';

const { mockCities, mockStations, mockPlaces } = vi.hoisted(() => ({
  mockCities: vi.fn(),
  mockStations: vi.fn(),
  mockPlaces: vi.fn(),
}));

vi.mock('../api/client', () => ({
  citiesApi: { search: mockCities },
  stationsApi: { search: mockStations },
  placesApi: { search: mockPlaces },
}));

vi.mock('../lib/i18n', () => ({
  t: { subscribe: (fn: (v: (k: string) => string) => void) => { fn((k: string) => k); return () => {}; } },
}));

function place(name: string, city: string, lat: number, lon: number) {
  return {
    name,
    city,
    address: '',
    country: 'Brazil',
    countrycode: 'BR',
    category: 'place' as const,
    lat,
    lon,
  };
}

const props = {
  value: '',
  lat: null,
  lon: null,
  kind: 'city' as const,
  onchange: () => {},
};

describe('PlaceInput', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockCities.mockResolvedValue([]);
    mockStations.mockResolvedValue([]);
    mockPlaces.mockResolvedValue([]);
  });

  /* Photon returns the same node twice under different labels: "Rio de Janeiro"
   * gives Itaboraí once as its own city and once with the state as its city, at
   * byte-identical coordinates. The list used to be keyed on that coordinate
   * pair, and a duplicate key is a hard error in Svelte — it took the whole page
   * down behind the app's error boundary ("This page didn't load."). */
  it('renders results that share a coordinate pair without throwing', async () => {
    mockCities.mockResolvedValue([
      place('Itaboraí', 'Itaboraí', -22.7496231, -42.8557428),
      place('Itaboraí', 'Rio de Janeiro', -22.7496231, -42.8557428),
    ]);
    const { container } = render(PlaceInput, { props });

    await fireEvent.input(container.querySelector('input')!, {
      target: { value: 'Rio de Janeiro' },
    });

    await waitFor(() => expect(container.querySelectorAll('.station-result')).toHaveLength(2), {
      timeout: 2000,
    });
  });

  it('searches cities through the city endpoint', async () => {
    const { container } = render(PlaceInput, { props });

    await fireEvent.input(container.querySelector('input')!, { target: { value: 'Belém' } });

    await waitFor(() => expect(mockCities).toHaveBeenCalledWith('Belém'), { timeout: 2000 });
    expect(mockStations).not.toHaveBeenCalled();
  });

  // A city's `address` is the city itself ("Oslo" under "Oslo"), which
  // distinguishes nothing; the country is what separates Oslo from Oslo.
  it('labels a city with its region and country, not its address', async () => {
    mockCities.mockResolvedValue([
      { ...place('Oslo', 'Marshall', 48.195, -97.131), country: 'United States', address: 'Marshall' },
    ]);
    const { container } = render(PlaceInput, { props });

    await fireEvent.input(container.querySelector('input')!, { target: { value: 'Oslo' } });

    await waitFor(() => expect(container.querySelector('.station-where')).toBeInTheDocument(), {
      timeout: 2000,
    });
    expect(container.querySelector('.station-where')?.textContent).toBe('Marshall, United States');
  });

  it('drops the region from the label when it just repeats the name', async () => {
    mockCities.mockResolvedValue([
      { ...place('Oslo', 'Oslo', 59.97, 10.77), country: 'Norway' },
    ]);
    const { container } = render(PlaceInput, { props });

    await fireEvent.input(container.querySelector('input')!, { target: { value: 'Oslo' } });

    await waitFor(() => expect(container.querySelector('.station-where')).toBeInTheDocument(), {
      timeout: 2000,
    });
    expect(container.querySelector('.station-where')?.textContent).toBe('Norway');
  });

  it('leaves what was typed in place when the geocoder fails', async () => {
    mockCities.mockRejectedValue(new Error('offline'));
    const { container } = render(PlaceInput, { props });

    await fireEvent.input(container.querySelector('input')!, { target: { value: 'Belém' } });

    await waitFor(() => expect(container.querySelector('.station-hint')).toBeInTheDocument(), {
      timeout: 2000,
    });
    expect(container.querySelectorAll('.station-result')).toHaveLength(0);
  });

  /* Venues are drawn before addresses, but the arrow keys used to step through
   * the geocoder's own order: with an address first in the response, Enter on
   * the first row picked that address instead of the venue shown there. */
  it('picks the highlighted row as drawn, venues before addresses', async () => {
    const onchange = vi.fn();
    mockPlaces.mockResolvedValue([
      { ...place('Rua Augusta 100', 'São Paulo', -23.55, -46.65), category: 'address' as const },
      place('Hotel Augusta', 'São Paulo', -23.56, -46.66),
    ]);
    const { container } = render(PlaceInput, { props: { ...props, kind: 'stay' as const, onchange } });
    const input = container.querySelector('input')!;

    await fireEvent.input(input, { target: { value: 'Augusta' } });
    await waitFor(() => expect(container.querySelectorAll('.station-result')).toHaveLength(2), {
      timeout: 2000,
    });
    expect(container.querySelector('.station-result .station-name')!.textContent).toBe('Hotel Augusta');

    await fireEvent.keyDown(input, { key: 'ArrowDown' });
    await fireEvent.keyDown(input, { key: 'Enter' });

    expect(onchange).toHaveBeenLastCalledWith(expect.objectContaining({ name: 'Hotel Augusta' }));
  });

  it('a search moved to another day asks again instead of answering from the old day', async () => {
    mockPlaces.mockResolvedValue([place('Lama Temple', 'Beijing', 39.94, 116.41)]);
    const poi = { ...props, kind: 'poi' as const, near: { lat: 39.9, lon: 116.4, km: 150 } };
    const { container, rerender } = render(PlaceInput, { props: poi });
    const input = container.querySelector('input')!;
    await fireEvent.input(input, { target: { value: 'temple' } });
    await waitFor(() => expect(mockPlaces).toHaveBeenCalledTimes(1), { timeout: 2000 });
    await rerender({ ...poi, near: { lat: 30.65, lon: 104.06, km: 150 } });
    await fireEvent.input(input, { target: { value: 'temple' } });
    await waitFor(() => expect(mockPlaces).toHaveBeenCalledTimes(2), { timeout: 2000 });
    expect(mockPlaces).toHaveBeenLastCalledWith('temple', 'poi', { lat: 30.65, lon: 104.06, km: 150 });
  });

  it('clearing the field while a nearby search is out shows no "nothing near" note', async () => {
    let answer!: (v: unknown[]) => void;
    mockPlaces.mockImplementation(() => new Promise((r) => (answer = r)));
    const poi = { ...props, kind: 'poi' as const, near: { lat: 39.9, lon: 116.4, km: 150 } };
    const { container } = render(PlaceInput, { props: poi });
    const input = container.querySelector('input')!;
    await fireEvent.input(input, { target: { value: 'muralha' } });
    await waitFor(() => expect(mockPlaces).toHaveBeenCalled(), { timeout: 2000 });
    await fireEvent.input(input, { target: { value: '' } });
    answer([]);
    await new Promise((r) => setTimeout(r, 0));
    expect(container.querySelector('[data-testid="place-none-near"]')).toBeNull();
  });
});
