import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';
import TripDayCard from './TripDayCard.svelte';
import type { PlanItem, TripStay } from '../api/types';

const { mockCreateItem, mockUpdateItem, mockSearch } = vi.hoisted(() => ({
  mockCreateItem: vi.fn(),
  mockUpdateItem: vi.fn(),
  mockSearch: vi.fn(),
}));

vi.mock('../api/client', () => ({
  plannerApi: { createItem: mockCreateItem, updateItem: mockUpdateItem, deleteItem: vi.fn() },
  dayNotesApi: { upsert: vi.fn(), save: vi.fn() },
  placesApi: { search: mockSearch },
  stationsApi: { search: vi.fn() },
  citiesApi: { search: vi.fn() },
}));

vi.mock('../lib/i18n', () => {
  const store = <T,>(v: T) => ({
    subscribe: (fn: (v: T) => void) => {
      fn(v);
      return () => {};
    },
  });
  return { t: store((k: string) => k), locale: store('en') };
});

const item: PlanItem = {
  id: 'i1', date: '2026-12-22', time: null, title: 'Cidade Proibida', notes: null,
  place_name: null, lat: null, lon: null, status: 'todo', sort_order: 0,
};

const hotel = {
  id: 's1', kind: 'hotel', check_in_date: '2026-12-20', check_out_date: '2026-12-25',
  check_in_datetime: '2026-12-20T07:00:00Z', check_out_datetime: '2026-12-25T03:00:00Z',
  place: { name: 'Houhaiyuan', address: null, lat: 39.9365, lon: 116.3839, timezone: 'Asia/Shanghai', country_code: 'CN' },
} as unknown as TripStay;

function renderCard() {
  return render(TripDayCard, {
    props: {
      tripId: 't1',
      date: '2026-12-22',
      flights: [],
      stays: [hotel],
      initialContent: { note: '', items: [] },
      planItems: [item],
    },
  });
}

describe('TripDayCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockCreateItem.mockResolvedValue({ id: 'new' });
    mockUpdateItem.mockResolvedValue({});
  });

  it('reads a leading time when adding an item, as the planner does', async () => {
    renderCard();
    const add = screen.getByPlaceholderText('organizer.add_item');
    await fireEvent.input(add, { target: { value: '07:20 Muralha' } });
    await fireEvent.submit(add.closest('form')!);
    expect(mockCreateItem).toHaveBeenCalledWith('t1', { title: 'Muralha', time: '07:20', date: '2026-12-22', status: 'todo' });
    expect(await screen.findByText('07:20')).toBeTruthy();
  });

  it('sets an item\'s time and place, searching near the night\'s stay', async () => {
    mockSearch.mockResolvedValue([
      { name: 'Forbidden City', lat: 39.9163, lon: 116.3972, city: 'Beijing', countrycode: 'CN', address: '', category: 'poi' },
    ]);
    renderCard();
    await fireEvent.click(screen.getByTestId('item-details'));
    const form = screen.getByTestId('item-details-form');
    await fireEvent.input(form.querySelector('input[type="time"]')!, { target: { value: '08:30' } });
    await fireEvent.input(screen.getByPlaceholderText('organizer.place_placeholder'), { target: { value: 'Forbidden' } });
    const result = await screen.findByText('Forbidden City', {}, { timeout: 2000 });
    expect(mockSearch).toHaveBeenCalledWith('Forbidden', 'poi', { lat: 39.9365, lon: 116.3839, km: 150 });
    await fireEvent.mouseDown(result.closest('button')!);
    await fireEvent.submit(form);
    expect(mockUpdateItem).toHaveBeenCalledWith('t1', 'i1', {
      time: '08:30', place_name: 'Forbidden City', lat: 39.9163, lon: 116.3972,
    });
    await waitFor(() => expect(screen.queryByTestId('item-details-form')).toBeNull());
    expect(screen.getByText('📍 Forbidden City')).toBeTruthy();
    expect(screen.getByText('08:30')).toBeTruthy();
  });

  it('clearing the place takes its pin with it', async () => {
    renderCard();
    await fireEvent.click(screen.getByTestId('item-details'));
    const form = screen.getByTestId('item-details-form');
    await fireEvent.submit(form);
    expect(mockUpdateItem).toHaveBeenCalledWith('t1', 'i1', { time: null, place_name: null, lat: null, lon: null });
  });

  it('says when nothing lies near the day, rather than offering far-away places', async () => {
    mockSearch.mockResolvedValue([]);
    renderCard();
    await fireEvent.click(screen.getByTestId('item-details'));
    await fireEvent.input(screen.getByPlaceholderText('organizer.place_placeholder'), { target: { value: 'muralha da china' } });
    expect(await screen.findByTestId('place-none-near', {}, { timeout: 2000 })).toBeTruthy();
  });

  it('an older save failing does not undo a newer one', async () => {
    let failFirst!: (e: Error) => void;
    mockUpdateItem
      .mockImplementationOnce(() => new Promise((_, reject) => (failFirst = reject)))
      .mockResolvedValueOnce({});
    renderCard();
    for (const time of ['08:00', '09:00']) {
      await fireEvent.click(screen.getByTestId('item-details'));
      const form = screen.getByTestId('item-details-form');
      await fireEvent.input(form.querySelector('input[type="time"]')!, { target: { value: time } });
      await fireEvent.submit(form);
    }
    failFirst(new Error('500'));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.getByText('09:00')).toBeTruthy();
    expect(screen.queryByText('08:00')).toBeNull();
  });

  it('a failed add gives the draft back, but not over something typed since', async () => {
    let fail!: (e: Error) => void;
    mockCreateItem.mockImplementationOnce(() => new Promise((_, reject) => (fail = reject)));
    renderCard();
    const add = screen.getByPlaceholderText('organizer.add_item') as HTMLInputElement;
    await fireEvent.input(add, { target: { value: '07:20 Muralha' } });
    await fireEvent.submit(add.closest('form')!);
    await fireEvent.input(add, { target: { value: 'Almoço' } });
    fail(new Error('500'));
    await new Promise((r) => setTimeout(r, 0));
    expect(add.value).toBe('Almoço');
  });

  it('two failed saves put back what the server last confirmed', async () => {
    const fails: ((e: Error) => void)[] = [];
    mockUpdateItem.mockImplementation(() => new Promise((_, reject) => fails.push(reject)));
    renderCard();
    for (const time of ['08:00', '09:00']) {
      await fireEvent.click(screen.getByTestId('item-details'));
      const form = screen.getByTestId('item-details-form');
      await fireEvent.input(form.querySelector('input[type="time"]')!, { target: { value: time } });
      await fireEvent.submit(form);
    }
    fails[1](new Error('500'));
    await new Promise((r) => setTimeout(r, 0));
    fails[0](new Error('500'));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByText('08:00')).toBeNull();
    expect(screen.queryByText('09:00')).toBeNull();
  });

  it('an older save succeeding after a newer one failed is what the card shows', async () => {
    const answers: { ok: (v: unknown) => void; fail: (e: Error) => void }[] = [];
    mockUpdateItem.mockImplementation(() => new Promise((ok, fail) => answers.push({ ok, fail })));
    renderCard();
    for (const time of ['08:00', '09:00']) {
      await fireEvent.click(screen.getByTestId('item-details'));
      const form = screen.getByTestId('item-details-form');
      await fireEvent.input(form.querySelector('input[type="time"]')!, { target: { value: time } });
      await fireEvent.submit(form);
    }
    answers[1].fail(new Error('500'));
    await new Promise((r) => setTimeout(r, 0));
    answers[0].ok({});
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.getByText('08:00')).toBeTruthy();
  });

  it('three saves out of order: the one the server took is shown', async () => {
    const answers: { ok: (v: unknown) => void; fail: (e: Error) => void }[] = [];
    mockUpdateItem.mockImplementation(() => new Promise((ok, fail) => answers.push({ ok, fail })));
    renderCard();
    const submit = async (time: string) => {
      await fireEvent.click(screen.getByTestId('item-details'));
      const form = screen.getByTestId('item-details-form');
      await fireEvent.input(form.querySelector('input[type="time"]')!, { target: { value: time } });
      await fireEvent.submit(form);
    };
    await submit('08:00');
    await submit('09:00');
    answers[1].fail(new Error('500'));
    await new Promise((r) => setTimeout(r, 0));
    await submit('10:00');
    answers[0].ok({});
    await new Promise((r) => setTimeout(r, 0));
    answers[2].fail(new Error('500'));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.getByText('08:00')).toBeTruthy();
  });
});
