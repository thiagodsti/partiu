import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), update: vi.fn(), regenerate: vi.fn(), revoke: vi.fn(), trips: vi.fn() }));
vi.mock('../api/client', () => ({ calendarSubscriptionsApi: mocks, tripsApi: { list: mocks.trips } }));
vi.mock('../lib/i18n', async () => ({ t: (await import('svelte/store')).readable((key: string) => key) }));
import CalendarSubscriptionsPanel from './CalendarSubscriptionsPanel.svelte';
const item = { id: 1, name: 'Travel', scope: 'all', trip_id: null, event_filters: ['flights'], created_at: '2026-01-01', updated_at: '2026-01-01' };
describe('CalendarSubscriptionsPanel', () => {
  beforeEach(() => { vi.clearAllMocks(); mocks.list.mockResolvedValue([]); mocks.trips.mockResolvedValue({ trips: [] }); });
  it('reveals a newly created URL only until dismissed', async () => {
    mocks.create.mockResolvedValue({ ...item, feed_path: '/api/calendar-feeds/secret/travel.ics' });
    render(CalendarSubscriptionsPanel);
    await screen.findByText('calendar.empty');
    await fireEvent.input(screen.getByLabelText('calendar.name'), { target: { value: 'Travel' } });
    await fireEvent.click(screen.getByText('calendar.create'));
    await waitFor(() => expect(screen.getByLabelText('calendar.url')).toHaveProperty('value', `${window.location.origin}/api/calendar-feeds/secret/travel.ics`));
    await fireEvent.click(screen.getByText('calendar.dismiss'));
    expect(screen.queryByLabelText('calendar.url')).toBeNull();
  });
  it('edits, rotates and revokes a subscription', async () => {
    mocks.list.mockResolvedValue([item]); mocks.update.mockResolvedValue({ ...item, name: 'Changed' });
    mocks.regenerate.mockResolvedValue({ ...item, name: 'Changed', feed_path: '/api/calendar-feeds/new/travel.ics' });
    mocks.revoke.mockResolvedValue(null); vi.stubGlobal('confirm', () => true);
    render(CalendarSubscriptionsPanel);
    await screen.findByText('Travel');
    await fireEvent.click(screen.getByText('calendar.edit'));
    await fireEvent.input(screen.getByLabelText('calendar.name'), { target: { value: 'Changed' } });
    const scope = screen.getByLabelText('calendar.scope') as HTMLSelectElement;
    for (const option of Array.from(scope.options)) option.selected = option.value === 'owned';
    await fireEvent.change(scope);
    await fireEvent.click(screen.getByText('calendar.save'));
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ name: 'Changed', scope: 'owned', event_filters: ['flights'] })));
    await fireEvent.click(screen.getByText('calendar.rotate'));
    await screen.findByLabelText('calendar.url');
    await fireEvent.click(screen.getByText('calendar.revoke'));
    await waitFor(() => expect(screen.queryByLabelText('calendar.url')).toBeNull());
    expect(mocks.revoke).toHaveBeenCalledWith(1); vi.unstubAllGlobals();
  });
});
