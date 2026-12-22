/** The Today screen's forecast: which place a day's weather is for, and how a
 * WMO weather code reads. The forecast itself comes from GET /api/weather
 * (Open-Meteo through the server). */
import type { PlanStop, TripStay } from '../api/types';
import { weatherApi, type Forecast, type WeatherHour } from '../api/client';
import { stayForNight } from './today';

export interface WeatherSpot {
  lat: number;
  lon: number;
}

/** Where a day is spent, for its forecast: the night's stay, else the stay
 * checked out of that morning, else the planner's city for the day. Null when
 * none of them has a pin — no forecast rather than one for the wrong place. */
export function weatherSpot(stays: TripStay[], stops: PlanStop[], date: string): WeatherSpot | null {
  const candidates = [
    stayForNight(stays, date)?.place,
    stays.find((s) => s.check_out_date === date)?.place,
    stops.find((s) => s.start_date <= date && date < s.end_date),
    stops.find((s) => s.start_date <= date && date <= s.end_date),
  ];
  for (const c of candidates) {
    if (c && c.lat != null && c.lon != null) return { lat: c.lat, lon: c.lon };
  }
  return null;
}

/** ~11 km, the server's cache cell: two spots in one cell are one request. */
export function spotKey(spot: WeatherSpot): string {
  return `${spot.lat.toFixed(1)},${spot.lon.toFixed(1)}`;
}

/** A WMO weather code as an icon and a locale key (`weather.<key>`). */
export function describeWeather(code: number): { icon: string; key: string } {
  if (code === 0) return { icon: '☀️', key: 'clear' };
  if (code === 1) return { icon: '🌤️', key: 'mostly_clear' };
  if (code === 2) return { icon: '⛅', key: 'partly_cloudy' };
  if (code === 3) return { icon: '☁️', key: 'overcast' };
  if (code === 45 || code === 48) return { icon: '🌫️', key: 'fog' };
  if (code >= 51 && code <= 57) return { icon: '🌦️', key: 'drizzle' };
  if (code === 66 || code === 67) return { icon: '🌧️', key: 'freezing_rain' };
  if (code >= 61 && code <= 65) return { icon: '🌧️', key: 'rain' };
  if (code >= 71 && code <= 77) return { icon: '🌨️', key: 'snow' };
  if (code >= 80 && code <= 82) return { icon: '🌦️', key: 'showers' };
  if (code === 85 || code === 86) return { icon: '🌨️', key: 'snow_showers' };
  if (code >= 95) return { icon: '⛈️', key: 'thunderstorm' };
  return { icon: '🌡️', key: 'unknown' };
}

// The page re-reads the trip on every change someone makes, so forecasts are
// kept per cell for half an hour, until reload; a failure is dropped at once.
const FORECAST_TTL_MS = 30 * 60_000;
const forecasts = new Map<string, { at: number; answer: Promise<Forecast> }>();
const NONE: Forecast = { days: [], hours: [] };

/** The coming days and hours at a spot, through the server; empty when it
 * failed. */
export function forecastFor(spot: WeatherSpot, now = Date.now()): Promise<Forecast> {
  const key = spotKey(spot);
  const hit = forecasts.get(key);
  if (hit && now - hit.at < FORECAST_TTL_MS) return hit.answer;
  const answer = weatherApi.forecast(spot.lat, spot.lon).then(
    (r) => {
      if (!r.days.length) forecasts.delete(key);
      return { days: r.days, hours: r.hours ?? [] };
    },
    () => {
      forecasts.delete(key);
      return NONE;
    },
  );
  forecasts.set(key, { at: now, answer });
  return answer;
}

/** For tests. */
export function forgetForecasts(): void {
  forecasts.clear();
}

/** The forecast hour an instant falls in (10:30 reads the 10:00 hour).
 * Matched by instant, not by a wall clock, so no zone can pair an item with
 * another place's hour. */
export function hourAt(hours: WeatherHour[], at: Date | null): WeatherHour | undefined {
  if (!at) return undefined;
  const t = at.getTime();
  return hours.find((h) => {
    const start = Date.parse(h.at);
    return start <= t && t < start + 3_600_000;
  });
}
