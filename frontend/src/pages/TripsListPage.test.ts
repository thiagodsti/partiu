import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, fireEvent, waitFor } from '@testing-library/svelte';
import TripsListPage from './TripsListPage.svelte';

const { mockReceived, mockStays, mockList, mockSyncStatus, mockSyncNow, mockRefreshImage, mockToastsShow, mockReviewCount, mockUploadEml } = vi.hoisted(
  () => ({
    mockReceived: vi.fn(() => Promise.resolve({ items: [], forward_address: null as string | null })),
    mockStays: vi.fn(),
    mockReviewCount: vi.fn(() => Promise.resolve({ count: 0 })),
    mockUploadEml: vi.fn(),
    mockList: vi.fn(),
    mockSyncStatus: vi.fn(),
    mockSyncNow: vi.fn(),
    mockRefreshImage: vi.fn(),
    mockToastsShow: vi.fn(),
  }),
);

vi.mock('../api/client', () => ({
  tripsApi: { list: mockList, refreshImage: mockRefreshImage },
  syncApi: { status: mockSyncStatus, now: mockSyncNow, uploadEml: mockUploadEml },
  emailReviewApi: { count: mockReviewCount },
  receivedEmailsApi: {
    list: mockReceived,
    count: () => Promise.resolve({ count: 0 }),
    seen: () => Promise.resolve(null),
  },
  staysApi: { list: mockStays },
}));

vi.mock('../lib/toastStore', () => ({
  toasts: { show: mockToastsShow },
}));

vi.mock('../lib/tripImageStore', () => ({
  tripImageBust: {
    subscribe: (fn: (v: Record<string, number>) => void) => {
      fn({});
      return () => {};
    },
    bust: vi.fn(),
    urlFor: (_id: string) => '/api/trips/img',
  },
}));

vi.mock('../lib/i18n', () => ({
  t: {
    subscribe: (fn: (v: (key: string, opts?: unknown) => string) => void) => {
      fn((k: string, opts?: unknown) => {
        // The banner's day is the one string whose values a test reads.
        const values = (opts as { values?: { n: number; total: number } } | undefined)?.values;
        return k === 'today.day_of' && values ? `day ${values.n} of ${values.total}` : k;
      });
      return () => {};
    },
  },
}));

const futureDate = (daysFromNow: number) => {
  const d = new Date();
  d.setDate(d.getDate() + daysFromNow);
  return d.toISOString().slice(0, 10);
};

const TRIP = {
  id: 'trip-1',
  name: 'Paris Trip',
  start_date: futureDate(1),
  end_date: futureDate(10),
  origin_airport: 'GRU',
  destination_airport: 'CDG',
  booking_refs: [],
  flight_count: 2,
};

const SYNC_IDLE = {
  status: 'idle',
  last_synced_at: '2026-03-01T10:00:00Z',
  last_error: null,
  sync_interval_minutes: 10,
};

describe('TripsListPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockList.mockResolvedValue({ trips: [TRIP] });
    mockSyncStatus.mockResolvedValue(SYNC_IDLE);
    mockSyncNow.mockResolvedValue({});
    mockStays.mockResolvedValue([]);
  });

  it('shows loading screen initially', () => {
    mockList.mockReturnValue(new Promise(() => {}));
    mockSyncStatus.mockReturnValue(new Promise(() => {}));
    const { container } = render(TripsListPage);
    expect(container.querySelector('.loading-screen')).toBeInTheDocument();
  });

  it('welcomes someone with no trip yet, with the address to forward to', async () => {
    mockList.mockResolvedValueOnce({ trips: [] });
    mockReceived.mockResolvedValueOnce({ items: [], forward_address: 'ana@teda.work' });
    const { findByTestId } = render(TripsListPage);
    expect((await findByTestId('welcome-address')).textContent).toBe('ana@teda.work');
  });

  it('keeps the plain empty state when forwarding is not set up', async () => {
    mockList.mockResolvedValueOnce({ trips: [] });
    const { container, findByText } = render(TripsListPage);
    expect(await findByText('trips.empty_title')).toBeInTheDocument();
    expect(container.querySelector('[data-testid=welcome-card]')).toBeNull();
  });

  it('renders trip cards after loading', async () => {
    const { findByText } = render(TripsListPage);
    expect(await findByText('Paris Trip')).toBeInTheDocument();
  });

  it('renders the sync status bar', async () => {
    const { container } = render(TripsListPage);
    await waitFor(() =>
      expect(container.querySelector('#sync-status-bar')).toBeInTheDocument(),
    );
  });

  it('renders new trip button', async () => {
    const { container } = render(TripsListPage);
    await waitFor(() => {
      const link = container.querySelector('a[href="#/trips/new"]');
      expect(link).toBeInTheDocument();
    });
  });

  it('shows empty state when no active trips', async () => {
    mockList.mockResolvedValue({ trips: [] });
    const { container } = render(TripsListPage);
    await waitFor(() =>
      expect(container.querySelector('.empty-state')).toBeInTheDocument(),
    );
  });

  it('shows error state when list fails', async () => {
    mockList.mockRejectedValue(new Error('Network error'));
    const { findByText } = render(TripsListPage);
    expect(await findByText('Network error')).toBeInTheDocument();
  });

  it('calls syncApi.now when sync button is clicked', async () => {
    const { container } = render(TripsListPage);
    await waitFor(() =>
      expect(container.querySelector('#sync-status-bar')).toBeInTheDocument(),
    );

    const syncBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('trips.btn_sync'),
    );
    expect(syncBtn).toBeInTheDocument();
    await fireEvent.click(syncBtn!);
    await waitFor(() => expect(mockSyncNow).toHaveBeenCalledOnce());
  });

  it('shows success toast when sync starts', async () => {
    const { container } = render(TripsListPage);
    await waitFor(() =>
      expect(container.querySelector('#sync-status-bar')).toBeInTheDocument(),
    );

    const syncBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('trips.btn_sync'),
    );
    await fireEvent.click(syncBtn!);
    await waitFor(() => {
      expect(mockToastsShow).toHaveBeenCalledWith('Sync started!', 'success');
    });
  });

  it('shows error toast when sync fails', async () => {
    mockSyncNow.mockRejectedValue(new Error('Sync error'));
    const { container } = render(TripsListPage);
    await waitFor(() =>
      expect(container.querySelector('#sync-status-bar')).toBeInTheDocument(),
    );

    const syncBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('trips.btn_sync'),
    );
    await fireEvent.click(syncBtn!);
    await waitFor(() => {
      expect(mockToastsShow).toHaveBeenCalledWith(
        expect.stringContaining('Sync failed'),
        'error',
      );
    });
  });

  it('completed trips do not appear in the active list', async () => {
    const completedTrip = {
      ...TRIP,
      id: 'trip-2',
      name: 'Old Trip',
      start_date: '2020-01-01',
      end_date: '2020-01-10',
    };
    mockList.mockResolvedValue({ trips: [completedTrip] });
    const { container } = render(TripsListPage);
    await waitFor(() =>
      expect(container.querySelector('.empty-state')).toBeInTheDocument(),
    );
  });

  describe('the review count', () => {
    it('is read again after an .eml upload, even one that imported nothing', async () => {
      mockUploadEml.mockResolvedValue({ flights_created: 0, flights_updated: 0 });
      const { container } = render(TripsListPage);
      await waitFor(() => expect(mockReviewCount).toHaveBeenCalled());
      const before = mockReviewCount.mock.calls.length;

      const input = container.querySelector('input[type=file]') as HTMLInputElement;
      const file = new File(['From: x'], 'booking.eml', { type: 'message/rfc822' });
      Object.defineProperty(input, 'files', { value: [file] });
      await fireEvent.change(input);

      await waitFor(() => expect(mockUploadEml).toHaveBeenCalledOnce());
      await waitFor(() => expect(mockReviewCount.mock.calls.length).toBeGreaterThan(before));
    });

    it('is read again when a sync it started finishes', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      try {
        mockSyncNow.mockResolvedValue({});
        const { container } = render(TripsListPage);
        await waitFor(() =>
          expect(container.querySelector('#sync-status-bar')).toBeInTheDocument(),
        );
        await waitFor(() => expect(mockReviewCount).toHaveBeenCalled());
        const before = mockReviewCount.mock.calls.length;

        const syncBtn = Array.from(container.querySelectorAll('button')).find((b) =>
          b.textContent?.includes('trips.btn_sync'),
        );
        await fireEvent.click(syncBtn!);
        await waitFor(() => expect(mockSyncNow).toHaveBeenCalled());
        // The poll runs every 2s and re-reads the trips once the sync is idle.
        await vi.advanceTimersByTimeAsync(2100);
        await waitFor(() => expect(mockReviewCount.mock.calls.length).toBeGreaterThan(before));
      } finally {
        vi.useRealTimers();
      }
    });
  });

  describe('today banner', () => {
    // 23:00 UTC on 28 Nov: still the 28th on a phone on UTC, already the 29th
    // at a hotel in Beijing.
    const NOW = new Date('2026-11-28T23:00:00Z');
    const ONGOING = { ...TRIP, id: 'trip-on', name: 'China', start_date: '2026-11-27', end_date: '2026-12-01' };
    const BEIJING_STAY = {
      id: 's1',
      check_in_date: '2026-11-27',
      check_out_date: '2026-12-01',
      place: { name: 'Hotel', timezone: 'Asia/Shanghai' },
    };

    beforeEach(() => {
      vi.useFakeTimers({ toFake: ['Date'] });
      vi.setSystemTime(NOW);
    });
    afterEach(() => vi.useRealTimers());

    it("numbers the day where the traveller sleeps, as the Today screen does", async () => {
      mockList.mockResolvedValue({ trips: [ONGOING, TRIP] });
      mockStays.mockResolvedValue([BEIJING_STAY]);
      const { findByTestId } = render(TripsListPage);
      await waitFor(async () => expect((await findByTestId('today-banner-day')).textContent).toContain('day 3 of 5'));
      // Only the trip under way is asked for its stays.
      expect(mockStays).toHaveBeenCalledTimes(1);
      expect(mockStays).toHaveBeenCalledWith('trip-on');
    });

    it('reads the stays again when the list is read again (an import may add a hotel)', async () => {
      mockList.mockResolvedValue({ trips: [ONGOING] });
      mockStays.mockResolvedValueOnce([]).mockResolvedValue([BEIJING_STAY]);
      mockUploadEml.mockResolvedValue({ flights_created: 0, flights_updated: 0, stays_created: 1 });
      const { findByTestId, container } = render(TripsListPage);
      await waitFor(async () => expect((await findByTestId('today-banner-day')).textContent).toMatch(/day [23] of 5/));
      const input = container.querySelector('input[type="file"]') as HTMLInputElement;
      const file = new File(['x'], 'hotel.eml', { type: 'message/rfc822' });
      Object.defineProperty(input, 'files', { value: [file] });
      await fireEvent.change(input);
      await waitFor(async () => expect((await findByTestId('today-banner-day')).textContent).toContain('day 3 of 5'));
      expect(mockStays.mock.calls.length).toBeGreaterThanOrEqual(2);
    });

    it('drops the stays read before when a later reading fails', async () => {
      mockList.mockResolvedValue({ trips: [ONGOING] });
      mockStays.mockResolvedValueOnce([BEIJING_STAY]).mockRejectedValue(new Error('offline'));
      mockUploadEml.mockResolvedValue({ flights_created: 0, flights_updated: 0, stays_created: 1 });
      const { findByTestId, container } = render(TripsListPage);
      await waitFor(async () => expect((await findByTestId('today-banner-day')).textContent).toContain('day 3 of 5'));
      const input = container.querySelector('input[type="file"]') as HTMLInputElement;
      const file = new File(['x'], 'hotel.eml', { type: 'message/rfc822' });
      Object.defineProperty(input, 'files', { value: [file] });
      await fireEvent.change(input);
      await waitFor(async () => expect((await findByTestId('today-banner-day')).textContent).toContain('day 2 of 5'));
    });

    it("falls back to the device's date when the stays cannot be read", async () => {
      mockList.mockResolvedValue({ trips: [ONGOING] });
      mockStays.mockRejectedValue(new Error('offline'));
      const { findByTestId } = render(TripsListPage);
      expect((await findByTestId('today-banner-day')).textContent).toContain(
        `day ${new Date().getDate() === 28 ? 2 : 3} of 5`,
      );
    });
  });
});
