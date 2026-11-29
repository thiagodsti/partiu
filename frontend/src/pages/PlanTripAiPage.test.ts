import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, fireEvent, waitFor } from '@testing-library/svelte';
import { readable } from 'svelte/store';

const { mockPush, mockStatus, mockDraft, mockCreate } = vi.hoisted(() => ({
  mockPush: vi.fn(),
  mockStatus: vi.fn(),
  mockDraft: vi.fn(),
  mockCreate: vi.fn(),
}));

vi.mock('svelte-spa-router', () => ({ push: mockPush }));
vi.mock('../api/client', () => ({
  suggestionsApi: { status: mockStatus, tripDraft: mockDraft, createFromDraft: mockCreate },
}));
vi.mock('../lib/i18n', () => ({
  t: readable((key: string) => key),
  locale: readable('en'),
}));

import PlanTripAiPage from './PlanTripAiPage.svelte';

const DRAFT = {
  name: 'Lisbon and Porto',
  summary: 'Two cities.',
  stops: [
    {
      city: 'Lisbon',
      country_code: 'PT',
      nights: 3,
      why: 'River',
      ideas: [
        { title: 'Torre de Belém', why: 'Icon', category: 'sight', best_time: 'morning', day: 1 },
        { title: 'Tasca do Chico', why: 'Fado', category: 'nightlife', best_time: 'evening', day: 3 },
      ],
    },
    { city: 'Porto', country_code: 'PT', nights: 2, why: 'Wine', ideas: [] },
  ],
};

async function fillAndAsk(r: { getByTestId: (id: string) => HTMLElement }) {
  await fireEvent.input(r.getByTestId('ai-trip-where'), { target: { value: 'Portugal' } });
  await fireEvent.input(r.getByTestId('ai-trip-start'), { target: { value: '2027-05-10' } });
  await fireEvent.click(r.getByTestId('ai-trip-ask'));
  await waitFor(() => r.getByTestId('ai-trip-draft'));
}

describe('PlanTripAiPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockStatus.mockResolvedValue({ available: true, use_history: false, daily_limit: 40, used_today: 3 });
    mockDraft.mockResolvedValue(structuredClone(DRAFT));
    mockCreate.mockResolvedValue({ trip_id: 'new-trip' });
  });

  it('says so when the server has no AI', async () => {
    mockStatus.mockResolvedValue({ available: false, use_history: false, daily_limit: 40, used_today: 0 });
    const r = render(PlanTripAiPage);
    await waitFor(() => r.getByTestId('ai-trip-off'));
    expect(r.queryByTestId('ai-trip-ask')).toBeNull();
  });

  it('asks with what was filled in and shows the draft without writing anything', async () => {
    const r = render(PlanTripAiPage);
    await fillAndAsk(r);
    expect(mockDraft).toHaveBeenCalledWith({
      where: 'Portugal',
      start_date: '2027-05-10',
      nights: 7,
      pace: 'normal',
      interests: [],
      wish: null,
    });
    expect(r.getAllByTestId('ai-trip-stop')).toHaveLength(2);
    expect(mockCreate).not.toHaveBeenCalled();
  });

  it('creates the trip as edited: a city taken out, an idea left out, nights changed', async () => {
    const r = render(PlanTripAiPage);
    await fillAndAsk(r);
    // Lisbon goes to 2 nights: the day-3 idea then lands on its last day.
    const nights = r.getAllByLabelText('ai_trip.nights_in')[0];
    await fireEvent.change(nights, { target: { value: '2' } });
    // Leave out the first idea, and drop Porto.
    const boxes = r.container.querySelectorAll<HTMLInputElement>('.idea input[type="checkbox"]');
    await fireEvent.click(boxes[0]);
    await fireEvent.click(r.getAllByLabelText('ai_trip.remove_city')[1]); // Porto
    await fireEvent.click(r.getByTestId('ai-trip-create'));
    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
    const sent = mockCreate.mock.calls[0][0];
    expect(sent.start_date).toBe('2027-05-10');
    expect(sent.stops).toHaveLength(1);
    expect(sent.stops[0].nights).toBe(2);
    expect(sent.stops[0].ideas.map((i: { title: string; day: number }) => [i.title, i.day])).toEqual([['Tasca do Chico', 2]]);
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/trips/new-trip/plan'));
  });

  it('clearing the first day keeps the draft on the date it was asked for', async () => {
    const r = render(PlanTripAiPage);
    await fillAndAsk(r);
    await fireEvent.input(r.getByTestId('ai-trip-start'), { target: { value: '' } });
    expect(r.getAllByTestId('ai-trip-stop')).toHaveLength(2);
    await fireEvent.click(r.getByTestId('ai-trip-create'));
    await waitFor(() => expect(mockCreate.mock.calls[0][0].start_date).toBe('2027-05-10'));
  });

  it('the usage count is read again after a proposal', async () => {
    const r = render(PlanTripAiPage);
    await fillAndAsk(r);
    await waitFor(() => expect(mockStatus).toHaveBeenCalledTimes(2));
  });

  it('a failed request says why in words', async () => {
    mockDraft.mockRejectedValue(new Error('daily_limit'));
    const r = render(PlanTripAiPage);
    await fireEvent.input(r.getByTestId('ai-trip-where'), { target: { value: 'Japan' } });
    await fireEvent.input(r.getByTestId('ai-trip-start'), { target: { value: '2027-04-12' } });
    await fireEvent.click(r.getByTestId('ai-trip-ask'));
    await waitFor(() => expect(r.getByRole('alert').textContent).toContain('suggest.error_daily_limit'));
  });
});
