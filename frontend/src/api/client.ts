/**
 * API client — fetch() wrappers for all /api/* endpoints.
 * All functions return typed objects/arrays or throw on error.
 */

import type {
  DirectionsResponse,
  CalendarSubscription,
  CalendarSubscriptionInput,
  CreatedCalendarSubscription,
  PlanItem,
  PlanStop,
  PlanTask,
  TripPlan,
  ApiKey,
  ApiKeyScope,
  CreatedApiKey,
  TrashItem,
  RestoreResult,
  ActivityEntry,
  Trip,
  TripBudget,
  PackingItem,
  TripExpense,
  Participant,
  Guest,
  Balances,
  Flight,
  PaginatedFlights,
  Airport,
  SyncStatus,
  Settings,
  AircraftInfo,
  EmailData,
  TripsListResponse,
  AirportCountResponse,
  ImmichAlbumResponse,
  NotifPreferences,
  BoardingPass,
  TripBoardingPass,
  TripDocument,
  User,
  UserListItem,
  LoginResponse,
  OidcPollResponse,
  OidcStartResponse,
  PublicConfig,
  TripShare,
  TripInvitation,
  TrustedUser,
  TripDayNote,
  InAppNotification,
  VersionInfo,
  TripSegment,
  SegmentType,
  TripStay,
  TripCarRental,
  StayKind,
  StationResult,
  IntegrationStatus,
  PlaceResult,
  SuggestionsStatus,
  SuggestInterest,
  DestinationOption,
  TripDraft,
  TripDraftRequest,
  TripPace,
  TripRegion,
  SuggestRequest,
  LocatedPlace,
  DayBusy,
  ArrangeResponse,
  SuggestResponse,
  SuggestedStop,
} from './types';

import { scheduleTripSync, tripOfPath } from '../lib/offline';
import { accountGeneration, enqueue, isQueueable, supersede } from '../lib/outbox';

const newClientRef = () =>
  typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

const BASE = ''; // Same origin; Vite proxy handles /api in dev

interface RequestOptions {
  method: string;
  headers: Record<string, string>;
  body?: string;
  credentials: RequestCredentials;
}

/** Thrown for API errors that carry a machine-readable code + params, so the
 * caller can render a translated message instead of the raw (English-only) detail. */
export class ApiError extends Error {
  code?: string;
  params?: Record<string, string | number>;

  constructor(message: string, code?: string, params?: Record<string, string | number>) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.params = params;
  }
}

/** Thrown for a 401 — no session, or the session expired. The message is the
 * server's detail, unchanged, so callers that only show `err.message` keep working. */
export class UnauthorizedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'UnauthorizedError';
  }
}

async function _request<T>(method: string, path: string, body: unknown = null): Promise<T> {
  const opts: RequestOptions = {
    method,
    headers: {},
    credentials: 'include',
  };
  if (body !== null) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }

  // The account generation and the moment the request starts (lib/outbox.ts).
  const generation = method !== 'GET' ? accountGeneration() : 0;
  const startedAt = Date.now();
  let res: Response;
  try {
    res = await fetch(BASE + path, opts);
  } catch (err) {
    // No connection. A trip edit from the short list that can wait is kept
    // and sent later (lib/outbox.ts); everything else fails as before.
    if (method !== 'GET' && isQueueable(method, path)) {
      return (await enqueue(method, path, body, generation)) as T;
    }
    throw err;
  }

  // A write to a trip refreshes that trip's offline copy (lib/offline.ts).
  if (method !== 'GET' && res.ok) {
    // A queued edit to the same fields made *before* this request started is
    // older and must not land after it — only for this account's own write.
    if (generation === accountGeneration()) supersede(method, path, body, startedAt);
    const trip = tripOfPath(path);
    if (trip) scheduleTripSync(trip);
  }

  if (res.status === 204) return null as T;

  const data = await res.json().catch(() => ({}));

  if (!res.ok) {
    const d = data as { detail?: unknown; error?: string; message?: string; setup_required?: boolean };
    // Special marker so App.svelte can detect first-run state
    if (res.status === 503 && d.setup_required) {
      throw new Error('setup_required');
    }
    if (d.detail && typeof d.detail === 'object') {
      const nested = d.detail as { message?: string; error?: string; params?: Record<string, string | number> };
      throw new ApiError(nested.message || `HTTP ${res.status}`, nested.error, nested.params);
    }
    const detail = typeof d.detail === 'string' ? d.detail : undefined;
    const message = detail || d.error || d.message || `HTTP ${res.status}`;
    if (res.status === 401) throw new UnauthorizedError(message);
    throw new Error(message);
  }

  return data as T;
}

const get = <T>(path: string) => _request<T>('GET', path);
const post = <T>(path: string, body?: unknown) => _request<T>('POST', path, body ?? null);
const put = <T>(path: string, body?: unknown) => _request<T>('PUT', path, body ?? null);
const patch = <T>(path: string, body?: unknown) => _request<T>('PATCH', path, body ?? null);
const del = <T>(path: string) => _request<T>('DELETE', path);

// ---- Auth ----

export const authApi = {
  setup: (data: { username: string; password: string; smtp_recipient_address?: string }) =>
    post<User>('/api/auth/setup', data),
  login: (data: { username: string; password: string }) =>
    post<LoginResponse>('/api/auth/login', data),
  logout: () => post<{ ok: boolean }>('/api/auth/logout'),
  me: () => get<User>('/api/auth/me'),
  publicConfig: () => get<PublicConfig>('/api/auth/public-config'),
  changePassword: (data: { current_password: string; new_password: string; totp_code?: string }) =>
    post<{ ok: boolean }>('/api/auth/change-password', data),
  setup2fa: () => get<{ secret: string; uri: string }>('/api/auth/2fa/setup'),
  enable2fa: (code: string) => post<{ ok: boolean }>('/api/auth/2fa/enable', { code }),
  disable2fa: (data: { code?: string; password?: string }) =>
    post<{ ok: boolean }>('/api/auth/2fa/disable', data),
  verify2fa: (code: string) => post<User>('/api/auth/2fa/verify', { code }),
  updateMe: (data: { locale?: string; accent?: string; theme?: 'system' | 'light' | 'dark' }) =>
    patch<{ ok: boolean }>('/api/auth/me', data),
  // Sign-in through an OpenID Connect provider (backend/auth/oidc_routes.py).
  oidcStart: (data: { purpose: 'login' | 'link'; handoff: boolean }) =>
    post<OidcStartResponse>('/api/auth/oidc/start', data),
  oidcPoll: () => post<OidcPollResponse>('/api/auth/oidc/poll'),
  oidcUnlink: () => post<{ ok: boolean }>('/api/auth/oidc/unlink'),
};

// ---- Profile ----

export interface Profile {
  display_name: string | null;
  avatar_version: string | null;
}

/** Someone's photo; the version makes a new photo a new URL, never a cached one. */
export function avatarUrl(userId: string | number, version: string): string {
  return `/api/users/${userId}/avatar?v=${encodeURIComponent(version)}`;
}

export const profileApi = {
  update: (data: { display_name: string | null }) => patch<Profile>('/api/profile', data),
  /** The original file and the square framed in the page (in the photo's
   * pixels); the server crops and shrinks it. */
  uploadAvatar: async (file: File, crop?: { x: number; y: number; size: number }): Promise<Profile> => {
    const form = new FormData();
    form.append('file', file, file.name || 'photo.jpg');
    if (crop) {
      form.append('crop_x', String(crop.x));
      form.append('crop_y', String(crop.y));
      form.append('crop_size', String(crop.size));
    }
    const res = await fetch('/api/profile/avatar', { method: 'PUT', body: form, credentials: 'include' });
    if (!res.ok) {
      const data = (await res.json().catch(() => ({}))) as { detail?: string };
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    return res.json();
  },
  deleteAvatar: () => del<Profile>('/api/profile/avatar'),
};

// ---- Users ----

export const usersApi = {
  list: () => get<UserListItem[]>('/api/users'),
  create: (data: { username: string; password: string; is_admin?: boolean; smtp_recipient_address?: string }) =>
    post<User>('/api/users', data),
  update: (id: string | number, data: { is_admin?: boolean; smtp_recipient_address?: string; new_password?: string }) =>
    _request<{ ok: boolean }>('PATCH', `/api/users/${id}`, data),
  delete: (id: string | number) => del<{ ok: boolean }>(`/api/users/${id}`),
};

// ---- Trips ----

/** A trip end as the picker hands it over. The backend flattens this into the
 * `origin_*` / `destination_*` columns; an empty name clears the whole set. */
export interface TripPlaceInput {
  name: string;
  lat: number | null;
  lon: number | null;
  country_code: string | null;
}

export const tripsApi = {
  list: () => get<TripsListResponse>('/api/trips'),
  get: (id: number | string) => get<Trip>(`/api/trips/${id}`),
  create: (data: {
    name: string;
    start_date?: string;
    end_date?: string;
    origin_airport?: string;
    destination_airport?: string;
    booking_refs?: string[];
    origin?: TripPlaceInput;
    destinations?: TripPlaceInput[];
  }) => post<{ id: string }>('/api/trips', data),
  update: (id: number | string, data: Partial<Trip> & { origin?: TripPlaceInput; destinations?: TripPlaceInput[] }) =>
    patch<Trip>(`/api/trips/${id}`, data),
  delete: (id: number | string) => del<null>(`/api/trips/${id}`),
  addFlight: (tripId: number | string, flightId: number | string) =>
    post<null>(`/api/trips/${tripId}/flights/${flightId}`),
  removeFlight: (tripId: number | string, flightId: number | string) =>
    del<null>(`/api/trips/${tripId}/flights/${flightId}`),
  imageUrl: (id: string) => `/api/trips/${id}/image`,
  refreshImage: (id: string) => post<{ ok: boolean }>(`/api/trips/${id}/image/refresh`),
  createImmichAlbum: (id: string) => post<ImmichAlbumResponse>(`/api/trips/${id}/immich-album`),
  checkImmichAlbum: (id: string) => get<{ album_id: string | null; exists: boolean }>(`/api/trips/${id}/immich-album/status`),
  setRating: (id: string, rating: number | null) => put<{ rating: number | null }>(`/api/trips/${id}/rating`, { rating }),
  setNote: (id: string, note: string | null) => put<{ note: string | null }>(`/api/trips/${id}/note`, { note }),
  merge: (id: string, targetTripId: string) => post<{ target_trip_id: string }>(`/api/trips/${id}/merge`, { target_trip_id: targetTripId }),
};

// ---- Flights ----

export interface FlightListParams {
  tripId?: number | string;
  status?: string;
  limit?: number;
  offset?: number;
}

export const flightsApi = {
  list: (params: FlightListParams = {}) => {
    const qs = new URLSearchParams();
    if (params.tripId) qs.set('trip_id', String(params.tripId));
    if (params.status) qs.set('status', params.status);
    if (params.limit) qs.set('limit', String(params.limit));
    if (params.offset) qs.set('offset', String(params.offset));
    const q = qs.toString() ? `?${qs}` : '';
    return get<PaginatedFlights>(`/api/flights${q}`);
  },
  get: (id: number | string) => get<Flight>(`/api/flights/${id}`),
  aircraft: (id: number | string) => get<AircraftInfo>(`/api/flights/${id}/aircraft`),
  email: (id: number | string) => get<EmailData>(`/api/flights/${id}/email`),
  create: (data: Partial<Flight>) => post<Flight>('/api/flights', data),
  update: (id: number | string, data: Partial<Flight>) =>
    patch<Flight>(`/api/flights/${id}`, data),
  delete: (id: number | string) => del<null>(`/api/flights/${id}`),
  ungroup: (id: number | string) => post<{ trip_id: string }>(`/api/flights/${id}/ungroup`),
};

// ---- Trip Sharing ----

export const sharesApi = {
  shareTrip: (tripId: string, username: string) =>
    post<{ ok: boolean; status: string }>(`/api/trips/${tripId}/share`, { username }),
  listTripShares: (tripId: string) => get<TripShare[]>(`/api/trips/${tripId}/shares`),
  revokeTripShare: (tripId: string, userId: number) =>
    del<null>(`/api/trips/${tripId}/shares/${userId}`),
  leaveTrip: (tripId: string) => del<null>(`/api/trips/${tripId}/leave`),
  listInvitations: () => get<TripInvitation[]>('/api/trips/invitations'),
  acceptInvitation: (shareId: number) =>
    post<{ ok: boolean }>(`/api/trips/invitations/${shareId}/accept`),
  rejectInvitation: (shareId: number) =>
    post<{ ok: boolean }>(`/api/trips/invitations/${shareId}/reject`),
  listTrustedUsers: () => get<TrustedUser[]>('/api/settings/trusted-users'),
  addTrustedUser: (username: string) =>
    post<{ ok: boolean }>('/api/settings/trusted-users', { username }),
  removeTrustedUser: (userId: number) =>
    del<null>(`/api/settings/trusted-users/${userId}`),
};

// ---- Boarding Passes ----

export const boardingPassesApi = {
  list: (flightId: string | number) =>
    get<BoardingPass[]>(`/api/flights/${flightId}/boarding-passes`),
  upload: async (flightId: string | number, file: File): Promise<{ id: string }> => {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch(`/api/flights/${flightId}/boarding-passes`, {
      method: 'POST',
      body: form,
      credentials: 'include',
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({})) as { detail?: string };
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    return res.json();
  },
  imageUrl: (bpId: string) => `/api/boarding-passes/${bpId}/image`,
  delete: (bpId: string) => del<null>(`/api/boarding-passes/${bpId}`),
  listForTrip: (tripId: string) => get<TripBoardingPass[]>(`/api/trips/${tripId}/boarding-passes`),
};

// ---- Trip Documents ----

export const tripDocumentsApi = {
  list: (tripId: string) => get<TripDocument[]>(`/api/trips/${tripId}/documents`),
  upload: async (tripId: string, file: File): Promise<{ id: string; page_count: number }> => {
    const form = new FormData();
    form.append('file', file);
    const res = await fetch(`/api/trips/${tripId}/documents`, {
      method: 'POST',
      body: form,
      credentials: 'include',
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({})) as { detail?: string };
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    return res.json();
  },
  viewUrl: (docId: string, page = 0) => `/api/documents/${docId}/view?page=${page}`,
  /** The file as uploaded (the view only serves rendered pages). */
  downloadUrl: (docId: string) => `/api/documents/${docId}/download`,
  delete: (docId: string) => del<null>(`/api/documents/${docId}`),
};

// ---- Sync ----

export const syncApi = {
  status: () => get<SyncStatus>('/api/sync/status'),
  now: () => post<null>('/api/sync/now'),
  fullSync: () => post<null>('/api/sync/full-sync'),
  uploadEml: async (files: File[]): Promise<{ emails_processed: number; flights_created: number; flights_updated: number; stays_created: number; flights_cancelled: number }> => {
    const form = new FormData();
    for (const f of files) form.append('files', f);
    const res = await fetch('/api/sync/upload-eml', { method: 'POST', body: form, credentials: 'include' });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail ?? res.statusText);
    }
    return res.json();
  },
};

// ---- Airports ----

// ---- Stats ----

export const statsApi = {
  get: (year?: number) =>
    get<{
      total_km: number;
      total_co2_kg: number;
      total_flights: number;
      total_hours: number;
      unique_airports: number;
      unique_countries: number;
      /** Exact counts from ground legs and stays. There is deliberately no
       * ground distance — see the stats service for why. */
      ground_legs: number;
      nights_away: number;
      earth_laps: number;
      longest_flight_km: number;
      longest_flight_route: string;
      top_routes: { key: string; count: number }[];
      top_airports: { key: string; count: number }[];
      top_airlines: { key: string; count: number; label: string | null }[];
      years: string[];
      visited_countries: string[];
      flights_by_period: { label: string; count: number }[];
      flight_breakdown: { route: string; flight: string; km: number; co2_kg: number; trip_name: string }[];
    }>(`/api/stats${year ? `?year=${year}` : ''}`),
};

export const airportsApi = {
  get: (iata: string) => get<Airport>(`/api/airports/${iata}`),
  search: (q: string) => get<Airport[]>(`/api/airports/search?q=${encodeURIComponent(q)}`),
};

// ---- Settings ----

export interface SettingsUpdatePayload {
  gmail_address?: string;
  gmail_app_password?: string;
  sync_interval_minutes?: number;
  immich_url?: string;
  immich_api_key?: string;
  default_currency?: string;
  /** Admin only: make an account at the first OpenID Connect sign-in. */
  oidc_auto_signup?: boolean;
  /** Admin only: route the mail in my mailbox to users by recipient. */
  mail_route_by_recipient?: boolean;
}

// ---- Notifications ----

export const notificationsApi = {
  vapidPublicKey: () => get<{ public_key: string }>('/api/notifications/vapid-public-key'),
  vapidStatus: () => get<{ configured: boolean; source: string; public_key: string | null }>('/api/notifications/vapid/status'),
  generateVapidKeys: () => post<{ ok: boolean; public_key: string; source: string }>('/api/notifications/vapid/generate'),
  subscribe: (subscription: PushSubscriptionJSON) =>
    post<{ ok: boolean }>('/api/notifications/subscribe', { subscription }),
  unsubscribe: (endpoint: string) =>
    _request<{ ok: boolean }>('DELETE', '/api/notifications/subscribe', { endpoint }),
  getPreferences: () => get<NotifPreferences>('/api/notifications/preferences'),
  updatePreferences: (prefs: Partial<NotifPreferences>) =>
    post<NotifPreferences & { ok: boolean }>('/api/notifications/preferences', prefs),
  testPush: () => post<{ ok: boolean; sent: number }>('/api/notifications/test'),
  clearBadge: () => post<{ ok: boolean }>('/api/notifications/badge/clear'),
  inbox: () => get<InAppNotification[]>('/api/notifications/inbox'),
  inboxCount: () => get<{ unread: number }>('/api/notifications/inbox/count'),
  markAllRead: () => post<{ ok: boolean; marked: number }>('/api/notifications/inbox/read-all'),
  markRead: (id: number) => post<{ ok: boolean }>(`/api/notifications/inbox/${id}/read`),
  deleteNotification: (id: number) => del<null>(`/api/notifications/inbox/${id}`),
};

export const plannerApi = {
  get: (tripId: string) => get<TripPlan>(`/api/trips/${tripId}/plan`),
  routeSuggestion: (tripId: string) =>
    get<{ stops: SuggestedStop[] }>(`/api/trips/${tripId}/plan/route-suggestion`),
  createStop: (tripId: string, data: Omit<PlanStop, 'id' | 'notes'> & { notes?: string | null }) =>
    post<{ id: string }>(`/api/trips/${tripId}/plan/stops`, data),
  updateStop: (tripId: string, id: string, data: Partial<Omit<PlanStop, 'id'>>) =>
    patch<null>(`/api/trips/${tripId}/plan/stops/${id}`, data),
  deleteStop: (tripId: string, id: string) => del<null>(`/api/trips/${tripId}/plan/stops/${id}`),
  createItem: (tripId: string, data: Partial<Omit<PlanItem, 'id' | 'sort_order'>> & { title: string }) =>
    post<{ id: string }>(`/api/trips/${tripId}/plan/items`, data),
  updateItem: (tripId: string, id: string, data: Partial<Omit<PlanItem, 'id'>>) =>
    patch<null>(`/api/trips/${tripId}/plan/items/${id}`, data),
  deleteItem: (tripId: string, id: string) => del<null>(`/api/trips/${tripId}/plan/items/${id}`),
  createTask: (tripId: string, data: { text: string; assignee_type?: 'user' | 'guest' | null; assignee_id?: number | null }) =>
    post<{ id: string }>(`/api/trips/${tripId}/plan/tasks`, data),
  updateTask: (tripId: string, id: string, data: Partial<Omit<PlanTask, 'id' | 'sort_order'>>) =>
    patch<null>(`/api/trips/${tripId}/plan/tasks/${id}`, data),
  deleteTask: (tripId: string, id: string) => del<null>(`/api/trips/${tripId}/plan/tasks/${id}`),
};

export const suggestionsApi = {
  status: () => get<SuggestionsStatus>('/api/suggestions/status'),
  setUseHistory: (use_history: boolean) => put<{ use_history: boolean }>('/api/suggestions/prefs', { use_history }),
  /** Places for a route stop (`stop_id`) or a day (`date`). Writes nothing to the plan. */
  suggest: (tripId: string, data: SuggestRequest) =>
    post<SuggestResponse>(`/api/trips/${tripId}/plan/suggestions`, data),
  /** One picked suggestion on the map; null when the map does not know it. */
  locate: (tripId: string, data: { stop_id?: string | null; date?: string | null; name: string }) =>
    post<LocatedPlace | null>(`/api/trips/${tripId}/plan/suggestions/locate`, data),
  /** A proposed order and start times for a day's items. Writes nothing. */
  arrange: (tripId: string, data: { date: string; busy: DayBusy[] }) =>
    post<ArrangeResponse>(`/api/trips/${tripId}/plan/arrange`, data),
  /** Destinations that fit a wish, for a traveller who named none. */
  destinations: (data: {
    wish: string;
    leaving_from: string | null;
    start_date: string;
    nights: number;
    pace: TripPace;
    interests: SuggestInterest[];
    exclude: string[];
    regions: TripRegion[];
  }) => post<{ options: DestinationOption[] }>('/api/suggestions/trip-draft/destinations', data),
  /** A whole trip proposed from a description. Writes nothing. */
  tripDraft: (data: TripDraftRequest) => post<TripDraft>('/api/suggestions/trip-draft', data),
  /** The draft on screen revised as asked. Writes nothing. */
  refineDraft: (data: {
    draft: TripDraft;
    change: string;
    start_date: string;
    pace: TripPace;
    interests: SuggestInterest[];
  }) => post<TripDraft>('/api/suggestions/trip-draft/refine', data),
  /** The edited draft written as a trip, with its stops and ideas. */
  createFromDraft: (draft: TripDraft & { start_date: string }) =>
    post<{ trip_id: string }>('/api/suggestions/trip-draft/create', draft),
};

export const dayNotesApi = {
  list: (tripId: string) => get<TripDayNote[]>(`/api/trips/${tripId}/day-notes`),
  upsert: (tripId: string, date: string, content: string) =>
    _request<{ ok: boolean }>('PATCH', `/api/trips/${tripId}/day-notes/${date}`, { content }),
};

export type PresencePage = 'trip' | 'plan' | 'today';

export interface TripViewer {
  user_id: number;
  username: string;
  display_name?: string | null;
  avatar_version?: string | null;
  page: PresencePage;
}

/** Events on a trip's live stream (backend/presence/dto.py). */
export type LiveEvent =
  | { type: 'hello'; viewers: TripViewer[]; revision: number; changed: boolean; changed_by: string | null }
  | { type: 'presence'; viewers: TripViewer[] }
  | { type: 'change'; revision: number; by: string | null; mine: boolean };

export function liveUrl(tripId: string, page: PresencePage, lastEventId: string | null): string {
  const q = new URLSearchParams({ page });
  if (lastEventId) q.set('last_event_id', lastEventId);
  return `${BASE}/api/trips/${tripId}/live?${q}`;
}

export interface ExpenseWriteData {
  /** Set once per create; see expensesApi.create. */
  client_ref?: string;
  description: string;
  amount: number;
  currency: string;
  paid_by?: { type: 'user' | 'guest'; id: number };
  participants?: { type: 'user' | 'guest'; id: number }[];
}

export const expensesApi = {
  list: (tripId: string) => get<TripExpense[]>(`/api/trips/${tripId}/expenses`),
  /** Every create carries a fresh `client_ref`: a retry of it — the offline
   * outbox sending it again after a lost response — is one expense, not two. */
  create: (tripId: string, data: ExpenseWriteData) =>
    post<{ id: string; ok: boolean }>(`/api/trips/${tripId}/expenses`, {
      ...data,
      client_ref: data.client_ref ?? newClientRef(),
    }),
  update: (tripId: string, expenseId: string, data: Partial<ExpenseWriteData>) =>
    patch<{ ok: boolean }>(`/api/trips/${tripId}/expenses/${expenseId}`, data),
  delete: (tripId: string, expenseId: string) =>
    del<null>(`/api/trips/${tripId}/expenses/${expenseId}`),
  participants: (tripId: string) =>
    get<Participant[]>(`/api/trips/${tripId}/expenses/participants`),
  balances: (tripId: string) => get<Balances>(`/api/trips/${tripId}/expenses/balances`),
};

export interface SegmentPlaceInput {
  name: string;
  lat?: number | null;
  lon?: number | null;
  country_code?: string | null;
}

export interface SegmentWriteData {
  type: SegmentType;
  departure: SegmentPlaceInput;
  arrival: SegmentPlaceInput;
  /** Naive local time at the respective station ("2026-10-04T08:00"); the
   * backend converts to UTC using each station's own timezone. */
  departure_datetime: string;
  arrival_datetime: string;
  operator?: string | null;
  number?: string | null;
  booking_reference?: string | null;
  seat?: string | null;
  notes?: string | null;
}

/** The way between the Today map's places, from the operator's router. */
export const DIRECTIONS_MAX_POINTS = 25; // backend/directions/routes.py MAX_POINTS

/** One day of forecast, dated in the place's own timezone. */
export interface WeatherDay {
  date: string;
  /** WMO weather code (lib/weather.describeWeather). */
  code: number;
  max_c: number;
  min_c: number;
  rain_chance: number | null;
}

/** One hour of forecast; `at` is the hour's start as a UTC instant. */
export interface WeatherHour {
  at: string;
  code: number;
  temp_c: number;
  rain_chance: number | null;
}

export interface Forecast {
  days: WeatherDay[];
  hours: WeatherHour[];
}

export const weatherApi = {
  /** The coming days at a point; `days` is empty when the service failed. */
  forecast: (lat: number, lon: number) =>
    get<{ available: boolean } & Forecast>(
      `/api/weather?lat=${lat.toFixed(4)}&lon=${lon.toFixed(4)}`,
    ),
};

export const directionsApi = {
  /** Asked in runs of at most DIRECTIONS_MAX_POINTS points, each sharing its
   * first point with the previous run's last, so a long day is not refused
   * whole; the legs come back in order. */
  legs: async (points: [number, number][]): Promise<DirectionsResponse> => {
    const runs: [number, number][][] = [];
    for (let start = 0; start < points.length - 1; start += DIRECTIONS_MAX_POINTS - 1) {
      runs.push(points.slice(start, start + DIRECTIONS_MAX_POINTS));
    }
    const answers = await Promise.allSettled(
      runs.map((run) =>
        post<DirectionsResponse>('/api/directions', { points: run.map(([lat, lon]) => ({ lat, lon })) }),
      ),
    );
    // One run failing leaves its legs straight lines, not the whole day.
    if (answers.every((a) => a.status === 'rejected')) throw (answers[0] as PromiseRejectedResult).reason;
    return {
      available: answers.some((a) => a.status === 'fulfilled' && a.value.available),
      legs: answers.flatMap((a, i) =>
        a.status === 'fulfilled' && a.value.available
          ? a.value.legs
          : Array<null>(runs[i].length - 1).fill(null),
      ),
    };
  },
};

export const segmentsApi = {
  list: (tripId: string) => get<TripSegment[]>(`/api/trips/${tripId}/segments`),
  create: (tripId: string, data: SegmentWriteData) =>
    post<{ id: string; ok: boolean }>(`/api/trips/${tripId}/segments`, data),
  update: (tripId: string, segmentId: string, data: Partial<SegmentWriteData>) =>
    patch<{ ok: boolean }>(`/api/trips/${tripId}/segments/${segmentId}`, data),
  delete: (tripId: string, segmentId: string) =>
    del<null>(`/api/trips/${tripId}/segments/${segmentId}`),
};

export interface StayPlaceInput {
  name: string;
  address?: string | null;
  /** The address in the local script, for a taxi driver ("" clears it). */
  local_address?: string | null;
  lat?: number | null;
  lon?: number | null;
  country_code?: string | null;
}

export interface StayWriteData {
  kind: StayKind;
  place: StayPlaceInput;
  /** Naive local time at the property ("2026-10-04T15:00"); the backend
   * converts to UTC and records the local calendar date alongside it. */
  check_in_datetime: string;
  check_out_datetime: string;
  booking_reference?: string | null;
  confirmation?: string | null;
  contact?: string | null;
  room_type?: string | null;
  guests?: number | null;
  notes?: string | null;
}

export const staysApi = {
  list: (tripId: string) => get<TripStay[]>(`/api/trips/${tripId}/stays`),
  create: (tripId: string, data: StayWriteData) =>
    post<{ id: string; ok: boolean }>(`/api/trips/${tripId}/stays`, data),
  update: (tripId: string, stayId: string, data: Partial<StayWriteData>) =>
    patch<{ ok: boolean }>(`/api/trips/${tripId}/stays/${stayId}`, data),
  delete: (tripId: string, stayId: string) => del<null>(`/api/trips/${tripId}/stays/${stayId}`),
};

/** One end of a rental as the form submits it. `timezone` is never sent — the
 * backend derives it from the coordinates, as it does for a stay's property. */
export interface RentalPlaceInput {
  name: string;
  address?: string | null;
  lat: number | null;
  lon: number | null;
  country_code: string | null;
}

export interface CarRentalWriteData {
  vendor: string;
  pickup: RentalPlaceInput;
  dropoff: RentalPlaceInput;
  /** Naive local time at the counter, e.g. "2026-03-29T09:30". */
  pickup_datetime: string;
  dropoff_datetime: string;
  booking_reference?: string | null;
  vehicle?: string | null;
  driver_name?: string | null;
  notes?: string | null;
}

export const carRentalsApi = {
  list: (tripId: string) => get<TripCarRental[]>(`/api/trips/${tripId}/car-rentals`),
  create: (tripId: string, data: CarRentalWriteData) =>
    post<{ id: string; ok: boolean }>(`/api/trips/${tripId}/car-rentals`, data),
  update: (tripId: string, rentalId: string, data: Partial<CarRentalWriteData>) =>
    patch<{ ok: boolean }>(`/api/trips/${tripId}/car-rentals/${rentalId}`, data),
  delete: (tripId: string, rentalId: string) =>
    del<null>(`/api/trips/${tripId}/car-rentals/${rentalId}`),
};

export const stationsApi = {
  search: (q: string, kind?: string) =>
    get<StationResult[]>(
      `/api/stations/search?q=${encodeURIComponent(q)}${kind ? `&kind=${kind}` : ''}`,
    ),
};

/** Accommodation and street addresses, for the stay picker. Separate from
 * stationsApi because the station search is tag-filtered to stations — a hotel
 * reaching it would land in the train-station dropdown. */
export const placesApi = {
  /* `near` biases the ranking towards a point: the organizer passes the middle
   * of the trip's route, so a sight's name finds the one on this trip. */
  /* With `km` the ranking becomes a filter: only what lies that close to the
   * point, unless the query names another city (a search for one day). */
  search: (q: string, kind: 'stay' | 'poi' = 'stay', near?: { lat: number; lon: number; km?: number } | null) =>
    get<PlaceResult[]>(
      `/api/places/search?q=${encodeURIComponent(q)}&kind=${kind}` +
        (near ? `&lat=${near.lat.toFixed(2)}&lon=${near.lon.toFixed(2)}` : '') +
        (near?.km ? `&within_km=${near.km}` : ''),
    ),
};

/** Cities, towns and villages — a trip's own ends. Separate from placesApi
 * because that one is tag-filtered to accommodation and addresses: a city
 * reaching it would come back as a street. */
export const citiesApi = {
  search: (q: string) => get<PlaceResult[]>(`/api/cities/search?q=${encodeURIComponent(q)}`),
};

/** A budget belongs to a person, not a trip: these read and write the caller's
 * own row, so a collaborator's budget is never touched. */
export const budgetApi = {
  get: (tripId: string) => get<TripBudget>(`/api/trips/${tripId}/budget`),
  /** `members` omitted leaves an existing budget's member list alone, so
   *  saving an amount can never silently un-share it. */
  set: (tripId: string, amount: number, currency: string, members?: { type: 'user' | 'guest'; id: number }[]) =>
    put<{ ok: boolean }>(`/api/trips/${tripId}/budget`, { amount, currency, members }),
  clear: (tripId: string) => del<{ ok: boolean }>(`/api/trips/${tripId}/budget`),
};

export const guestsApi = {
  list: () => get<Guest[]>('/api/guests'),
  /* `created: false` means the name already named one of your guests and that
   * one came back instead — a person is not a row. `name` is then the stored
   * spelling, not what was typed. A caller that appends the result to a list
   * must check the flag, or it shows the same person twice. */
  create: (name: string) =>
    post<{ id: number; ok: boolean; created: boolean; name: string }>('/api/guests', { name }),
  update: (guestId: number, name: string) => patch<Guest>(`/api/guests/${guestId}`, { name }),
  /* `force` accepts taking the guest off the trips they are on — without it a
   * guest on a roster comes back as 409 `guest_on_trips` naming them, because
   * the delete cascades those rows away and that is not something to do
   * silently. An expense naming them is refused whatever force says. */
  delete: (guestId: number, force = false) =>
    del<null>(`/api/guests/${guestId}${force ? '?force=true' : ''}`),

  /* A trip's own roster, separate from the address book above: who is
   * travelling with you on *this* trip. `listForTrip` is what the expense
   * payer/split pickers are ultimately bounded by. */
  listForTrip: (tripId: string) => get<Guest[]>(`/api/trips/${tripId}/guests`),
  addToTrip: (tripId: string, guestId: number) =>
    post<Guest>(`/api/trips/${tripId}/guests`, { guest_id: guestId }),
  removeFromTrip: (tripId: string, guestId: number) =>
    del<null>(`/api/trips/${tripId}/guests/${guestId}`),
};

export const packingApi = {
  list: (tripId: string) => get<PackingItem[]>(`/api/trips/${tripId}/packing`),
  create: (tripId: string, text: string) =>
    post<{ id: string; ok: boolean }>(`/api/trips/${tripId}/packing`, { text }),
  update: (tripId: string, itemId: string, data: { text?: string; checked?: boolean }) =>
    patch<{ ok: boolean }>(`/api/trips/${tripId}/packing/${itemId}`, data),
  delete: (tripId: string, itemId: string) =>
    del<null>(`/api/trips/${tripId}/packing/${itemId}`),
  clearChecked: (tripId: string) =>
    post<null>(`/api/trips/${tripId}/packing/clear-checked`),
};

export interface ReviewHints {
  flight_numbers: string[];
  airports: string[];
  dates: string[];
  times: string[];
  booking_reference: string | null;
  excerpt: string[];
}

export interface ReviewCandidate {
  id: string;
  sender: string | null;
  subject: string | null;
  email_date: string | null;
  hints: ReviewHints;
  booking_reference: string | null;
}

export interface ReviewLeg {
  flight_number: string;
  departure_airport: string;
  arrival_airport: string;
  /** Local time at each airport, "YYYY-MM-DDTHH:MM". */
  departure_datetime: string;
  arrival_datetime: string;
  booking_reference: string;
}

export const emailReviewApi = {
  list: () => get<{ items: ReviewCandidate[]; ai_available: boolean }>('/api/email-review'),
  count: () => get<{ count: number }>('/api/email-review/count'),
  draft: (id: string) =>
    post<{ legs: (ReviewLeg & { doubts: Record<string, string> })[] }>(`/api/email-review/${id}/draft`),
  importLegs: (id: string, legs: ReviewLeg[]) =>
    post<{ flight_ids: string[]; trip_ids: string[] }>(`/api/email-review/${id}/import`, { legs }),
  dismiss: (id: string) => post<null>(`/api/email-review/${id}/dismiss`),
  ignoreSender: (id: string) => post<{ dismissed: number }>(`/api/email-review/${id}/ignore-sender`),
  ignoredSenders: () => get<{ domain: string; created_at: string }[]>('/api/email-review/ignored-senders'),
  stopIgnoring: (domain: string) => del<null>(`/api/email-review/ignored-senders/${encodeURIComponent(domain)}`),
};

/** A mail the user sent to their Partiu address and what became of it
 * (backend/received_emails). */
export interface ReceivedEmail {
  message_id: string;
  subject: string | null;
  sender: string | null;
  email_date: string | null;
  received_at: string;
  outcome: 'imported' | 'review' | 'nothing' | 'error';
  reason: 'incomplete_legs' | 'airline_no_itinerary' | 'no_booking' | null;
  detail: string | null;
  trip_id: string | null;
  trip_name: string | null;
  seen: boolean;
}

export const receivedEmailsApi = {
  list: () =>
    get<{ items: ReceivedEmail[]; forward_address: string | null }>('/api/received-emails'),
  count: () => get<{ count: number }>('/api/received-emails/count'),
  /** These mails were on screen (never ones that arrived since). */
  seen: (messageIds: string[]) =>
    post<null>('/api/received-emails/seen', { message_ids: messageIds }),
  /** These mails off the list for good. */
  dismiss: (messageIds: string[]) =>
    post<null>('/api/received-emails/dismiss', { message_ids: messageIds }),
};

export const integrationsApi = {
  list: () => get<IntegrationStatus[]>('/api/settings/admin/integrations'),
};

export const versionApi = {
  get: () => get<VersionInfo>('/api/version'),
};

export const settingsApi = {
  get: () => get<Settings>('/api/settings'),
  update: (data: SettingsUpdatePayload) => post<Settings>('/api/settings', data),
  testImap: (data: { imap_host?: string; imap_port?: number; gmail_address?: string; gmail_app_password?: string }) =>
    post<{ ok: boolean; message: string }>('/api/settings/test-imap', data),
  testImmich: () => post<{ ok: boolean; message: string }>('/api/settings/test-immich'),
  airportCount: () => get<AirportCountResponse>('/api/settings/airports/count'),
  reloadAirports: () => post<AirportCountResponse>('/api/settings/airports/reload'),
};

// ---- Trash & activity ----

export const trashApi = {
  list: () => get<TrashItem[]>('/api/trash'),
  restore: (id: number) => post<RestoreResult>(`/api/trash/${id}/restore`),
  purge: (id: number) => del<null>(`/api/trash/${id}`),
};

export const activityApi = {
  list: (limit = 100) => get<ActivityEntry[]>(`/api/activity?limit=${limit}`),
};

export const apiKeysApi = {
  list: () => get<ApiKey[]>('/api/api-keys'),
  create: (body: { name: string; scope: ApiKeyScope; expires_in_days: number | null }) =>
    post<CreatedApiKey>('/api/api-keys', body),
  revoke: (id: number) => del<null>(`/api/api-keys/${id}`),
};

export const calendarSubscriptionsApi = {
  list: () => get<CalendarSubscription[]>('/api/calendar-subscriptions'),
  create: (body: CalendarSubscriptionInput) => post<CreatedCalendarSubscription>('/api/calendar-subscriptions', body),
  update: (id: number, body: CalendarSubscriptionInput) => patch<CalendarSubscription>(`/api/calendar-subscriptions/${id}`, body),
  regenerate: (id: number) => post<CreatedCalendarSubscription>(`/api/calendar-subscriptions/${id}/regenerate`),
  revoke: (id: number) => del<null>(`/api/calendar-subscriptions/${id}`),
};
