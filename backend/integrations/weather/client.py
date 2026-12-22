"""Today's and tomorrow's weather where the traveller sleeps, from Open-Meteo.

Used by the Today screen. **On by default** against Open-Meteo's public API
(decided with the user on 2026-12-22): it is free, needs no key, covers the
whole world and is offered for exactly this kind of non-commercial use (10,000
calls a day; one trip costs a few). What leaves the server is a coordinate
rounded to ~10 km, with no name, trip or account. Emptying ``WEATHER_URL``
switches it off; pointing it at another Open-Meteo-compatible server moves it.
Self-hosting Open-Meteo is possible but means downloading weather-model runs
all day, which is why the public one is the default here and Photon's
reasoning (self-host it) does not carry over.

Answers are cached per ~10 km cell for an hour, so everyone on a trip — and
every reload of the Today screen — costs one request an hour at most; callers
arriving together for one cell wait for the first one's answer.

Days are dated in the zone of the **original** point, worked out here as the
stays work theirs out (``airports.timezone``) and sent explicitly: Open-Meteo's
``timezone=auto`` would read the rounded cell's zone, which near a border is
the neighbour's (a Galician point rounds into Portugal, an hour apart). Hours
come back as real instants (``timeformat=unixtime``), so the Today screen
matches an item to its hour by instant, never by a wall clock that may belong
to another zone.
"""

import logging
import threading
import time
from concurrent.futures import Future
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx

from ...airports.timezone import get_timezone_for_coords
from ...config import settings

logger = logging.getLogger(__name__)

PUBLIC_WEATHER_URL = "https://api.open-meteo.com"
_TIMEOUT = 8.0
FORECAST_DAYS = 3

_CACHE_TTL_SECONDS = 3600.0
_CACHE_MAX_ENTRIES = 512
# Keyed on (cell, zone): one cell can straddle a border.
_cache: dict[tuple[float, float, str], tuple[float, dict]] = {}
_cache_lock = threading.Lock()
# The request under way for a cell, if any: callers arriving meanwhile wait
# for its answer — a failure included — instead of asking again. Removed as
# soon as it settles, so nothing here outlives a request.
_inflight: dict[tuple[float, float, str], Future] = {}


def base_url() -> str:
    return (settings.WEATHER_URL or "").strip().rstrip("/")


def is_configured() -> bool:
    return bool(base_url())


def clear_cache() -> None:
    """For tests, which must not see a forecast another test warmed."""
    with _cache_lock:
        _cache.clear()
        _inflight.clear()


def _cell(lat: float, lon: float) -> tuple[float, float]:
    # ~11 km: close enough for a day's forecast, and all a third party learns.
    return (round(lat, 1), round(lon, 1))


def _ask(lat: float, lon: float, zone: str) -> dict | None:
    try:
        response = httpx.get(
            f"{base_url()}/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "daily": ",".join(
                    (
                        "weather_code",
                        "temperature_2m_max",
                        "temperature_2m_min",
                        "precipitation_probability_max",
                    )
                ),
                "hourly": ",".join(("weather_code", "temperature_2m", "precipitation_probability")),
                "timezone": zone,
                "timeformat": "unixtime",
                "forecast_days": FORECAST_DAYS,
            },
            timeout=_TIMEOUT,
        )
        response.raise_for_status()
        body = response.json()
        # Open-Meteo stamps each day as local midnight under ONE offset, the
        # answer's `utc_offset_seconds`, not the zone's offset on that day: read
        # through the zone's rules, the day after a clock change went back would
        # land on 23:00 the day before. Adding the offset is what its docs say.
        offset = body.get("utc_offset_seconds")
        tz = ZoneInfo(body.get("timezone") or zone)
        daily = body["daily"]
        days = []
        for i, stamp in enumerate(daily["time"]):
            if isinstance(offset, int):
                date = datetime.fromtimestamp(int(stamp) + offset, UTC).date().isoformat()
            else:
                date = datetime.fromtimestamp(int(stamp), tz).date().isoformat()
            code = daily["weather_code"][i]
            high = daily["temperature_2m_max"][i]
            low = daily["temperature_2m_min"][i]
            if code is None or high is None or low is None:
                continue
            rain = daily.get("precipitation_probability_max", [None] * len(daily["time"]))[i]
            days.append(
                {
                    "date": date,
                    "code": int(code),
                    "max_c": round(float(high)),
                    "min_c": round(float(low)),
                    "rain_chance": None if rain is None else int(rain),
                }
            )
        hourly = body.get("hourly") or {}
        hours = []
        stamps = hourly.get("time") or []
        rains = hourly.get("precipitation_probability") or [None] * len(stamps)
        for i, stamp in enumerate(stamps):
            code = hourly["weather_code"][i]
            temp = hourly["temperature_2m"][i]
            if code is None or temp is None:
                continue
            rain = rains[i] if i < len(rains) else None
            hours.append(
                {
                    # The hour's start as a UTC instant.
                    "at": datetime.fromtimestamp(int(stamp), UTC)
                    .isoformat()
                    .replace("+00:00", "Z"),
                    "code": int(code),
                    "temp_c": round(float(temp)),
                    "rain_chance": None if rain is None else int(rain),
                }
            )
        return {"days": days, "hours": hours}
    except Exception as e:
        logger.warning("Weather forecast failed: %s", e)
        return None


def forecast(lat: float, lon: float) -> dict | None:
    """``{"days": [...], "hours": [...]}`` at (lat, lon), or None (off, or the
    service failed)."""
    if not is_configured():
        return None
    zone = get_timezone_for_coords(lat, lon) or "UTC"
    key = (*_cell(lat, lon), zone)
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < _CACHE_TTL_SECONDS:
            return hit[1]
        pending = _inflight.get(key)
        leader = pending is None
        if leader:
            pending = Future()
            _inflight[key] = pending
    assert pending is not None
    if not leader:
        return pending.result()
    answer = None
    try:
        answer = _ask(key[0], key[1], zone)
    finally:
        with _cache_lock:
            # A failure is not cached: the service may be back in a minute.
            if answer is not None:
                if key not in _cache and len(_cache) >= _CACHE_MAX_ENTRIES:
                    _cache.pop(next(iter(_cache)))
                _cache[key] = (time.monotonic(), answer)
            _inflight.pop(key, None)
        pending.set_result(answer)
    return answer
