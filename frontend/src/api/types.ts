// TypeScript interfaces matching the FastAPI backend response shapes

export interface User {
  id: string;
  username: string;
  is_admin: boolean;
  smtp_recipient_address: string | null;
  totp_enabled?: boolean;
  locale?: string;
  /** Chosen accent preset. Stored on the user, not in the browser, so the app
   * looks the same on every device. The light/dark theme is deliberately not
   * here — that one stays per-device in localStorage. */
  accent?: string;
  /** The name others see (null: they see the username), and the photo's
   * version for `avatarUrl` (null: no photo). */
  display_name?: string | null;
  avatar_version?: string | null;
  /** Light/dark on the account (null: never chosen; see lib/themeStore). */
  theme?: 'system' | 'light' | 'dark' | null;
  announcement?: string;
  /** CARTO basemap key, supplied by the server at runtime (see MeResponseDTO). */
  carto_api_key?: string;
  /** True on a demo instance: the announcement banner is then permanent and
   * undismissable, because sharing one account is a standing fact here. */
  demo?: boolean;
  /** A router is configured (ROUTING_URL): the Today map asks for the way
   * between its places instead of drawing straight lines. */
  routing?: boolean;
  /** A forecast service is configured (WEATHER_URL): the Today screen shows
   * today's and tomorrow's weather where the traveller sleeps. */
  weather?: boolean;
  /** Linked to the OpenID Connect provider (Settings offers connect/disconnect). */
  oidc_linked?: boolean;
}

/** Server facts the login page can read before anyone has signed in.
 * `demo` is false on every ordinary install; only a deliberately-configured
 * demo instance publishes credentials here. */
export interface PublicConfig {
  demo: boolean;
  demo_username: string;
  demo_password: string;
  /** Sign-in through an OpenID Connect provider is offered, under this name. */
  oidc_enabled?: boolean;
  oidc_provider_name?: string;
  /** False when the username and password form does not work for this visitor:
   * the provider is the only way in (PASSWORD_LOGIN on the server). */
  password_login?: boolean;
}

export interface OidcStartResponse {
  authorization_url: string;
  /** Shown by the installed app and confirmed in the provider window; null
   * when the same browser comes back. */
  confirm_code: string | null;
}

/** The installed app's poll: still waiting, a link made, or the signed-in user. */
export type OidcPollResponse = { status: 'pending' } | { status: 'linked' } | User;

/** Either the 2FA challenge, or the same shape `/api/auth/me` returns —
 * server config included. Signing in does not remount the app, so anything
 * missing here stays missing until the next full load. */
export interface LoginResponse {
  requires_2fa?: boolean;
  id?: string;
  username?: string;
  is_admin?: boolean;
  smtp_recipient_address?: string | null;
  totp_enabled?: boolean;
  locale?: string;
  accent?: string;
  announcement?: string;
  carto_api_key?: string;
  demo?: boolean;
}

export interface UserListItem extends User {
  created_at: string;
}

export interface Trip {
  id: string;
  name: string;
  start_date: string | null;
  end_date: string | null;
  /** The dates the traveller declared, before any booking widens them. */
  planned_start_date?: string | null;
  planned_end_date?: string | null;
  origin_airport: string | null;
  destination_airport: string | null;
  /** The ends as the traveller typed them. Independent of the airport pair
   *  above, which is derived from the flights and rewritten on every change. */
  origin_place?: string | null;
  origin_lat?: number | null;
  origin_lon?: number | null;
  origin_country?: string | null;
  /** Every city the trip goes to, in the order they were listed. */
  destinations?: TripPlace[];
  booking_refs: string[];
  flight_count?: number;
  segment_count?: number;
  stay_count?: number;
  car_rental_count?: number;
  /** People on the trip besides its owner. Two numbers, not one: someone
   * invited has not joined yet, so adding a pending invite to the collaborator
   * count would claim a companion who may still decline. Carried on the trip
   * payload because `GET /api/trips/{id}/shares` is owner-only — a collaborator
   * deriving it from there would see nobody on a trip they are on. */
  collaborator_count?: number;
  pending_invite_count?: number;
  guest_count?: number;
  /** Distinct ground-transport types on the trip; lets the card say
   * "2 trains" instead of the generic "2 legs" when there is only one. */
  segment_types?: string[];
  /** The caller's own budget for this trip, when they have set one. Absent on
   * every trip that has none, which is most of them. */
  budget_amount?: number | null;
  budget_currency?: string | null;
  budget_spent?: number | null;
  flights?: Flight[];
  immich_album_id?: string | null;
  is_owner?: boolean;
  owner_username?: string | null;
  rating?: number | null;
  note?: string | null;
  expenses_total?: Record<string, number>;
  search_index?: string;
}

/** The caller's budget for a trip and their spend against it.
 *
 * `spent` is the caller's own *share*, not what they paid out, and `uncounted`
 * is per-currency spend outside the budget's currency — reported rather than
 * converted, since the app has no exchange rates. */
export interface TripBudget {
  amount: number | null;
  currency: string | null;
  /** The combined share of everyone in `members` — not what any one of them
   *  paid out. A bill split four ways costs a solo budget a quarter and a
   *  budget shared by two of those four a half, whoever held the card. */
  spent: number;
  uncounted: Record<string, number>;
  /** Who the budget belongs to, owner included. One name means it is yours
   *  alone, which is every budget written before sharing existed. */
  members: Participant[];
  /** Its creator. A member may edit the budget, so the panel says whose it is
   *  before offering to clear it. */
  owner_user_id: number | null;
  owner_username: string | null;
}

/** One place a trip goes to, as the traveller picked it. */
export interface TripPlace {
  name: string;
  lat: number | null;
  lon: number | null;
  country_code: string | null;
}

export type SegmentType = 'train' | 'bus' | 'ferry' | 'car';

/** One end of a trip segment. `lat`/`lon` are present when the station picker
 * matched a geocoder result, absent when the name was typed by hand — the map
 * skips segments missing either end's coordinates. */
export interface SegmentPlace {
  name: string;
  lat: number | null;
  lon: number | null;
  timezone: string | null;
  /** ISO-3166-1 alpha-2 from the geocoder; null when typed by hand. */
  country_code: string | null;
}

/** A manually-added non-flight transport leg (train, bus, ferry, car). */
export interface TripSegment {
  id: string;
  trip_id: string;
  type: SegmentType;
  operator: string | null;
  number: string | null;
  booking_reference: string | null;
  departure: SegmentPlace;
  departure_datetime: string;
  arrival: SegmentPlace;
  arrival_datetime: string;
  duration_minutes: number | null;
  seat: string | null;
  notes: string | null;
  created_by: number | null;
  created_by_username: string | null;
  created_at: string;
  updated_at: string;
}

export type StayKind = 'hotel' | 'airbnb' | 'hostel' | 'other';

/** Where a stay is. One place, unlike a segment's two.
 *
 * `address` is separate from `name` because they serve different readers: the
 * name titles the card, the address is what the calendar export puts in
 * LOCATION. `lat`/`lon` are null until the accommodation picker lands — a stay
 * without them is saved as text and left off the map. */
export interface StayPlace {
  name: string;
  address: string | null;
  /** The address in the local script (Chinese for a China property), kept
   * from a Trip.com confirmation or typed in; shown to a taxi driver. */
  local_address?: string | null;
  lat: number | null;
  lon: number | null;
  timezone: string | null;
  /** ISO-3166-1 alpha-2 from the geocoder; null when typed by hand. */
  country_code: string | null;
}

/** A booked place to sleep: hotel, Airbnb, hostel.
 *
 * `check_in_date` / `check_out_date` are the local calendar dates at the
 * property, computed by the backend. Prefer them over slicing the datetimes:
 * a 15:00 check-in at UTC-10 is the *next* day in UTC, so the instants band
 * onto the wrong planner day. */
export interface TripStay {
  id: string;
  trip_id: string;
  kind: StayKind;
  place: StayPlace;
  check_in_datetime: string;
  check_in_date: string;
  check_out_datetime: string;
  check_out_date: string;
  nights: number | null;
  booking_reference: string | null;
  confirmation: string | null;
  contact: string | null;
  room_type: string | null;
  guests: number | null;
  notes: string | null;
  created_by: number | null;
  created_by_username: string | null;
  created_at: string;
  updated_at: string;
}

/** One end of a car rental — where the car is collected, or handed back.
 *
 * Two of these on a rental rather than one, because one-way hires are ordinary.
 * `lat`/`lon` are null for a counter typed by hand: it saves, it just gets no
 * map pin and no timezone conversion. */
export interface RentalPlace {
  name: string;
  address: string | null;
  lat: number | null;
  lon: number | null;
  timezone: string | null;
  /** ISO-3166-1 alpha-2 from the geocoder; null when typed by hand. */
  country_code: string | null;
}

/** A hired vehicle held over a span of the trip.
 *
 * Deliberately not a `TripSegment`: a segment is a *drive* (two places, a
 * direction, time spent travelling), while a rental is a contract over days
 * with several drives or none inside it. See migration 0032.
 *
 * `pickup_date` / `dropoff_date` are the local calendar dates at each counter,
 * computed by the backend. Prefer them over slicing the datetimes, for the same
 * reason `TripStay` does: the instants are UTC and band onto the wrong day. */
export interface TripCarRental {
  id: string;
  trip_id: string;
  vendor: string;
  pickup: RentalPlace;
  pickup_datetime: string;
  pickup_date: string;
  dropoff: RentalPlace;
  dropoff_datetime: string;
  dropoff_date: string;
  /** Days the car is held, on local calendar dates. Not the billed period. */
  days: number | null;
  /** Whether the car is handed back somewhere other than where it was collected. */
  is_one_way: boolean;
  booking_reference: string | null;
  vehicle: string | null;
  driver_name: string | null;
  notes: string | null;
  created_by: number | null;
  created_by_username: string | null;
  created_at: string;
  updated_at: string;
}

/** One geocoder candidate, from either the station or the place search. */
export interface PlaceResult {
  name: string;
  city: string;
  /** One-line street address; often "" for a station. */
  address: string;
  country: string;
  /** ISO-3166-1 alpha-2. Recorded on the saved place, and what makes it count
   * toward visited countries in Stats. */
  countrycode: string;
  /** 'place' is a mapped venue, 'address' a street. The picker groups on it. */
  category: 'place' | 'address';
  lat: number;
  lon: number;
}

/** Kept as the old name so existing station callers read unchanged. */
export type StationResult = PlaceResult;

export type PlaceInputKind = SegmentType | 'stay' | 'city' | 'poi';

/** What PlaceInput hands back when the user picks a result or types freely. */
export interface PickedPlace {
  name: string;
  lat: number | null;
  lon: number | null;
  country_code: string | null;
  address: string | null;
}

export interface PackingItem {
  id: string;
  trip_id: string;
  text: string;
  checked: number;
  sort_order: number;
  created_by: number | null;
  created_at: string;
}

export interface Participant {
  type: 'user' | 'guest';
  id: number;
  name: string;
}

export interface TripExpense {
  id: string;
  trip_id: string;
  description: string;
  amount: number;
  currency: string;
  created_by: number | null;
  created_by_username: string | null;
  paid_by: Participant;
  participants: Participant[];
  created_at: string;
  updated_at: string;
}

export interface Guest {
  id: number;
  name: string;
  created_at: string;
}

export interface BalanceEntry {
  type: 'user' | 'guest';
  id: number;
  name: string;
  net: number;
}

export interface Balances {
  balances: Record<string, BalanceEntry[]>;
}

export interface TripShare {
  id: number;
  user_id: number;
  username: string;
  status: string;
  created_at: string;
  display_name?: string | null;
  avatar_version?: string | null;
}

export interface TripInvitation {
  id: number;
  trip_id: string;
  trip_name: string;
  invited_by_username: string;
  created_at: string;
}

export interface TrustedUser {
  user_id: number;
  username: string;
  created_at: string;
}

export interface Flight {
  id: string;
  user_id?: number | null;
  trip_id: string | null;
  flight_number: string;
  airline_code: string | null;
  airline_name: string | null;
  departure_airport: string;
  arrival_airport: string;
  departure_datetime: string | null;
  arrival_datetime: string | null;
  departure_timezone: string | null;
  arrival_timezone: string | null;
  departure_terminal: string | null;
  arrival_terminal: string | null;
  departure_gate: string | null;
  arrival_gate: string | null;
  duration_minutes: number | null;
  aircraft_type: string | null;
  aircraft_registration: string | null;
  seat: string | null;
  cabin_class: string | null;
  booking_reference: string | null;
  passenger_name: string | null;
  status: string | null;
  notes: string | null;
  email_subject: string | null;
  email_date: string | null;
  live_status: string | null;
  live_departure_delay: number | null;
  live_arrival_delay: number | null;
  live_departure_actual: string | null;
  live_arrival_estimated: string | null;
  live_status_fetched_at: string | null;
  // Migration 0034: an airline moved this flight (previous times kept), or
  // announced a move to its booking without printing the new itinerary.
  rescheduled_from_departure?: string | null;
  rescheduled_from_arrival?: string | null;
  rescheduled_at?: string | null;
  schedule_change_notice_at?: string | null;
}

export interface Airport {
  iata_code: string;
  name: string;
  city_name: string | null;
  country_code: string | null;
  latitude: number | null;
  longitude: number | null;
}

export interface SyncStatus {
  status: 'idle' | 'running' | 'error';
  last_synced_at: string | null;
  last_error: string | null;
  sync_interval_minutes: number | null;
  emails_processed: number | null;
  emails_total: number | null;
}

export interface Settings {
  gmail_address: string | null;
  gmail_app_password_set: boolean;
  sync_interval_minutes: number;
  first_sync_days: number;
  imap_host: string;
  imap_port: number;
  smtp_server_enabled: boolean;
  smtp_domain: string;
  smtp_server_port?: number;        // admin only
  oidc_auto_signup?: boolean | null; // admin only: accounts made at the first OIDC sign-in
  mail_route_by_recipient?: boolean | null; // admin only: my mailbox routes mail to users by recipient
  mail_routing?: boolean;           // some mailbox routes by recipient
  smtp_recipient_address: string;   // per-user
  smtp_allowed_senders: string;     // per-user
  immich_url: string;
  immich_api_key_set: boolean;
  default_currency: string;
}

export interface NotifPreferences {
  flight_reminder: boolean;
  checkin_reminder: boolean;
  trip_reminder: boolean;
  delay_alert: boolean;
  boarding_pass: boolean;
  new_flight: boolean;
}

export interface InAppNotification {
  id: number;
  type: string;
  title: string;
  body: string;
  url: string;
  read: boolean;
  created_at: string;
}

export interface BoardingPass {
  id: string;
  flight_id: string;
  passenger_name: string | null;
  seat: string | null;
  source_page: number;
  created_at: string;
}

export interface TripBoardingPass extends BoardingPass {
  flight_number: string | null;
  departure_airport: string | null;
  arrival_airport: string | null;
}

export interface TripDocument {
  id: string;
  trip_id: string;
  filename: string;
  mime_type: string;
  file_size: number;
  page_count: number;
  created_at: string;
}

export interface ImmichAlbumResponse {
  album_id: string;
  album_url: string | null;
  asset_count: number | null;
  already_exists: boolean;
}

export interface AircraftInfo {
  type_name: string | null;
  registration: string | null;
}

export interface EmailData {
  email_subject: string | null;
  html_body: string | null;
}

export interface PaginatedFlights {
  flights: Flight[];
  total: number;
  limit: number;
  offset: number;
}

export interface TripsListResponse {
  trips: Trip[];
}

export interface AirportCountResponse {
  count: number;
  /** How many carry the size/scheduled-service ranking that airport-name
   *  resolution needs. Short of `count` means names resolve without it. */
  ranked?: number;
}


export interface TripDayNote {
  date: string;
  content: string;
  updated_at: string;
  updated_by_username: string | null;
}

export interface VersionInfo {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
}

/** Configuration state of one optional third-party integration.
 *
 * Carries no key material by design — only whether something is set and which
 * environment variable sets it. `state` distinguishes Photon's three cases,
 * where a plain configured/not answer would report the out-of-the-box public
 * instance as a deliberate choice.
 */
export interface IntegrationStatus {
  key: string;
  configured: boolean;
  state: 'set' | 'unset' | 'public_instance' | 'self_hosted' | 'disabled';
  env_var: string | null;
}

// ---- Personal API keys (migration 0037) ----

export type ApiKeyScope = 'read' | 'write';

export interface ApiKey {
  id: number;
  name: string;
  prefix: string;
  scope: ApiKeyScope;
  created_at: string;
  last_used_at: string | null;
  expires_at: string | null;
}

/** Only the create response carries the secret, and only once. */
export interface CreatedApiKey extends ApiKey {
  key: string;
}

// ---- Trash & activity log (migration 0035) ----

export interface TrashItem {
  id: number;
  kind: 'trip' | 'flight';
  entity_id: string;
  label: string;
  summary: {
    start_date?: string | null;
    end_date?: string | null;
    flight_count?: number;
    stay_count?: number;
    segment_count?: number;
    expense_count?: number;
    rating?: number | null;
    has_notes?: boolean;
    departure_datetime?: string | null;
    trip_id?: string | null;
    booking_reference?: string | null;
  };
  deleted_at: string;
}

export interface RestoreResult {
  kind: 'trip' | 'flight';
  entity_id: string;
  label: string;
  restored: Record<string, number>;
  skipped: Record<string, number>;
}

export interface ActivityEntry {
  id: number;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  label: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

// ---- Trip organizer ----

/** A city on the planned route, with the dates you are there. */
export interface PlanStop {
  id: string;
  name: string;
  lat: number | null;
  lon: number | null;
  country_code: string | null;
  start_date: string;
  end_date: string;
  notes: string | null;
}

/** A route stop worked out from the stays and flights; not saved. */
export type SuggestedStop = Omit<PlanStop, 'id' | 'notes'>;

export type PlanItemStatus = 'idea' | 'todo' | 'booked' | 'done';

/** Something to do. `date` null = an idea not yet placed on a day. */
export interface PlanItem {
  id: string;
  date: string | null;
  time: string | null;
  title: string;
  notes: string | null;
  /** Where it happens, picked from the sights search; puts it on the map. */
  place_name: string | null;
  lat: number | null;
  lon: number | null;
  status: PlanItemStatus;
  sort_order: number;
  /** A suggested place's Wikipedia thumbnail, and the article it came from. */
  image_url?: string | null;
  image_page?: string | null;
}

/** A to-do before the trip, optionally assigned to someone on it. */
export interface PlanTask {
  id: string;
  text: string;
  done: boolean;
  assignee_type: 'user' | 'guest' | null;
  assignee_id: number | null;
  sort_order: number;
}

export interface TripPlan {
  stops: PlanStop[];
  items: PlanItem[];
  tasks: PlanTask[];
}

// ---- AI place suggestions ----

export type SuggestInterest = 'sights' | 'food' | 'museums' | 'nature' | 'nightlife' | 'kids' | 'budget';

export interface SuggestionsStatus {
  available: boolean;
  use_history: boolean;
  daily_limit: number;
  used_today: number;
}

export interface SuggestRequest {
  stop_id?: string | null;
  date?: string | null;
  interests: SuggestInterest[];
  wish?: string | null;
  exclude: string[];
}

export interface Suggestion {
  title: string;
  why: string;
  category: string;
  best_time: 'morning' | 'afternoon' | 'evening' | 'any';
  /** Placed by its Wikipedia article (photo and position) when it has one. */
  on_wikipedia: boolean;
  image_url: string | null;
  image_page: string | null;
  /** Null when no article and no map lookup placed it (yet). */
  lat: number | null;
  lon: number | null;
  /** The map's name in another script (四川博物院), when it was looked up. */
  local_name?: string | null;
}

export interface LocatedPlace {
  place_name: string;
  /** The map's name when it is in another script (四川博物院). */
  local_name: string | null;
  address: string;
  lat: number;
  lon: number;
}

export interface SuggestResponse {
  city: string;
  day: string | null;
  /** The booked stay there, when it is on the map: cards show their distance. */
  stay?: { name: string; lat: number; lon: number } | null;
  /** A stay booked there with no position: the panel says how to place it. */
  stay_without_pin?: string | null;
  suggestions: Suggestion[];
  unverified: number;
}

/** A fixed part of the day ("busy") the arranged plan must leave free. */
export interface DayBusy {
  start: string;
  end?: string | null;
  label: string;
}

export interface ArrangedItem {
  id: string;
  title: string;
  time: string | null;
  current_time: string | null;
  /** Booked with a time: it keeps that time. */
  fixed: boolean;
}

export interface ArrangeResponse {
  day: string;
  items: ArrangedItem[];
  tip: string | null;
}

// ---- A whole trip proposed by the AI ----

export type TripPace = 'relaxed' | 'normal' | 'packed';

export type TripRegion =
  | 'europe'
  | 'africa'
  | 'north_america'
  | 'central_america_caribbean'
  | 'south_america'
  | 'asia'
  | 'oceania';

export interface TripDraftRequest {
  /** What kind of trip ("beach and warm weather"); with no `where` the AI
   * chooses the destination. */
  wish: string | null;
  where: string | null;
  leaving_from: string | null;
  /** Continents to choose in when `where` is empty. */
  regions: TripRegion[];
  start_date: string;
  nights: number;
  pace: TripPace;
  interests: SuggestInterest[];
}

export interface DestinationOption {
  where: string;
  /** The city that stands for it on a map. */
  city: string;
  country_code: string | null;
  why: string;
  /** Its pin, found on the server's own Photon; null otherwise. */
  lat: number | null;
  lon: number | null;
}

export interface DraftIdea {
  title: string;
  why: string;
  category: string;
  best_time: 'morning' | 'afternoon' | 'evening' | 'any';
  /** Day of the stop, from 1 (the arrival day). */
  day: number;
}

export interface DraftStop {
  city: string;
  country_code: string | null;
  nights: number;
  why: string;
  ideas: DraftIdea[];
  /** Found on the map when proposed (the server's own Photon only). */
  lat?: number | null;
  lon?: number | null;
}

export interface TripDraft {
  name: string;
  summary: string;
  stops: DraftStop[];
}

/** One leg of the way between two of the Today map's places (POST /api/directions). */
export interface DirectionsLeg {
  mode: 'walk' | 'drive';
  /** [lat, lon] along the streets. */
  coords: [number, number][];
  distance_m: number;
  duration_s: number;
}

export interface DirectionsResponse {
  available: boolean;
  /** One per consecutive pair of points; null where there is no way. */
  legs: (DirectionsLeg | null)[];
}

export type CalendarScope = 'owned' | 'shared' | 'all' | 'trip';
export type CalendarFilter = 'flights' | 'stays' | 'stay_banners' | 'segments' | 'car_rentals' | 'booked_items' | 'completed_items' | 'trip_overview';
export interface CalendarSubscription {
  id: number;
  name: string;
  scope: CalendarScope;
  trip_id: string | null;
  event_filters: CalendarFilter[];
  created_at: string;
  updated_at: string;
}
export interface CalendarSubscriptionInput {
  name: string;
  scope: CalendarScope;
  trip_id: string | null;
  event_filters: CalendarFilter[];
}
export interface CreatedCalendarSubscription extends CalendarSubscription {
  feed_path: string;
}
