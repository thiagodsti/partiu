import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), update: vi.fn(), regenerate: vi.fn(), revoke: vi.fn(), trips: vi.fn() }));
vi.mock('../api/client', () => ({ calendarSubscriptionsApi: mocks, tripsApi: { list: mocks.trips } }));
vi.mock('../lib/i18n', async () => ({ t: (await import('svelte/store')).readable((key: string) => key) }));
import CalendarSubscriptionsPanel from './CalendarSubscriptionsPanel.svelte';
const item = { id: 1, name: 'Travel', scope: 'all', trip_id: null, event_filters: ['flights'], created_at: '2026-01-01', updated_at: '2026-01-01' };
const originalClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
function stubClipboard() {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: vi.fn().mockResolvedValue(undefined) } });
}
describe('CalendarSubscriptionsPanel', () => {
  beforeEach(() => { vi.clearAllMocks(); mocks.list.mockResolvedValue([]); mocks.trips.mockResolvedValue({ trips: [] }); });
  afterEach(() => {
    vi.unstubAllGlobals();
    if (originalClipboard) Object.defineProperty(navigator, 'clipboard', originalClipboard);
    else Reflect.deleteProperty(navigator, 'clipboard');
  });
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

  it('keeps the existing revealed URL and copy status while rotation is pending or fails', async () => {
    let rejectRotation!: (reason: Error) => void;
    mocks.list.mockResolvedValue([item]);
    mocks.regenerate.mockImplementation(() => new Promise((_resolve, reject) => { rejectRotation = reject; }));
    vi.stubGlobal('confirm', () => true);
    stubClipboard();
    const view = render(CalendarSubscriptionsPanel);
    await screen.findByText('Travel');

    // Reveal an existing URL, then establish a successful copy status.
    mocks.create.mockResolvedValue({ ...item, id: 2, feed_path: '/api/calendar-feeds/old/travel.ics' });
    await fireEvent.input(screen.getByLabelText('calendar.name'), { target: { value: 'New feed' } });
    await fireEvent.click(screen.getByText('calendar.create'));
    const url = `${window.location.origin}/api/calendar-feeds/old/travel.ics`;
    await waitFor(() => expect(screen.getByLabelText('calendar.url')).toHaveProperty('value', url));
    await fireEvent.click(screen.getByText('calendar.copy'));
    await screen.findByText('calendar.copied');

    await fireEvent.click(screen.getAllByText('calendar.rotate')[1]);
    expect(mocks.regenerate).toHaveBeenCalledWith(1);
    expect(screen.getByLabelText('calendar.url')).toHaveProperty('value', url);
    expect(screen.getByText('calendar.copied')).toBeTruthy();
    rejectRotation(new Error('rotation failed'));
    await screen.findByText('rotation failed');
    expect(screen.getByLabelText('calendar.url')).toHaveProperty('value', url);
    expect(screen.getByText('calendar.copied')).toBeTruthy();

    view.unmount();
  });

  it('replaces the revealed URL and clears copy status after successful rotation', async () => {
    mocks.list.mockResolvedValue([item]);
    mocks.create.mockResolvedValue({ ...item, id: 2, feed_path: '/api/calendar-feeds/old/travel.ics' });
    mocks.regenerate.mockResolvedValue({ ...item, feed_path: '/api/calendar-feeds/new/travel.ics' });
    vi.stubGlobal('confirm', () => true);
    stubClipboard();
    render(CalendarSubscriptionsPanel);
    await screen.findByText('Travel');
    await fireEvent.input(screen.getByLabelText('calendar.name'), { target: { value: 'New feed' } });
    await fireEvent.click(screen.getByText('calendar.create'));
    await screen.findByLabelText('calendar.url');
    await fireEvent.click(screen.getByText('calendar.copy'));
    await screen.findByText('calendar.copied');
    await fireEvent.click(screen.getAllByText('calendar.rotate')[1]);
    expect(mocks.regenerate).toHaveBeenCalledWith(1);
    await waitFor(() => expect(screen.getByLabelText('calendar.url')).toHaveProperty('value', `${window.location.origin}/api/calendar-feeds/new/travel.ics`));
    expect(screen.queryByText('calendar.copied')).toBeNull();
  });

  it('disables edit controls while a save is pending so newer drafts cannot be discarded', async () => {
    let resolveUpdate!: (value: typeof item) => void;
    mocks.list.mockResolvedValue([item]);
    mocks.update.mockImplementation(() => new Promise(resolve => { resolveUpdate = resolve; }));
    render(CalendarSubscriptionsPanel);
    await screen.findByText('Travel');
    await fireEvent.click(screen.getByText('calendar.edit'));
    const nameInput = screen.getByLabelText('calendar.name') as HTMLInputElement;
    await fireEvent.input(nameInput, { target: { value: 'Changed' } });
    await fireEvent.click(screen.getByText('calendar.save'));
    expect(nameInput.disabled).toBe(true);
    expect(screen.getByLabelText('calendar.scope')).toBeDisabled();
    expect(screen.getByText('calendar.cancel')).toBeDisabled();
    expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ name: 'Changed' }));
    resolveUpdate({ ...item, name: 'Changed' });
    await waitFor(() => expect(screen.getByLabelText('calendar.name')).toHaveValue(''));
  });
});
