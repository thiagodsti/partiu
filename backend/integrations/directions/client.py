"""The way between two places, from a self-hosted Valhalla.

Used by the Today screen's map: the day's places are joined along the streets
instead of by straight lines. Optional and **off by default** (``ROUTING_URL``
empty): there is no public default, because the public routers (OSRM's demo,
openrouteservice) limit use the way komoot's Photon does, and that is how
station search was taken down in production twice.

Each leg is asked for on its own rather than as one multi-stop trip. Valhalla
refuses a whole trip when one stop cannot be reached ("No path could be
found"), and a pin on a mountain path must not cost the rest of the day its
route: a leg without one simply stays a straight line on the map.

A leg is walked up to ``WALK_MAX_KM`` in a straight line and driven beyond:
nobody walks from the hotel to the Great Wall, and a two-hour walk on the map
would be a wrong answer presented as a right one. Driving here means a taxi
or a car; public transport is not routed (Valhalla's transit needs GTFS
timetables, which China does not publish openly).
"""

import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from ...config import settings

logger = logging.getLogger(__name__)

_TIMEOUT = 10.0
WALK_MAX_KM = 3.0
_MAX_PARALLEL = 4

_CACHE_TTL_SECONDS = 24 * 3600.0
_CACHE_MAX_ENTRIES = 1024
_cache: dict[tuple, tuple[float, dict | None]] = {}
_cache_lock = threading.Lock()


def is_configured() -> bool:
    return bool((settings.ROUTING_URL or "").strip())


def clear_cache() -> None:
    """For tests, which must not see a leg another test warmed."""
    with _cache_lock:
        _cache.clear()


def straight_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance in km."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def decode_polyline6(encoded: str) -> list[tuple[float, float]]:
    """Valhalla's shape: Google's polyline encoding at six decimal places."""
    coords: list[tuple[float, float]] = []
    index = lat = lon = 0
    while index < len(encoded):
        for which in (0, 1):
            shift = result = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if which == 0:
                lat += delta
            else:
                lon += delta
        coords.append((lat / 1e6, lon / 1e6))
    return coords


def _cache_key(a: tuple[float, float], b: tuple[float, float], mode: str) -> tuple:
    # ~10 m: the same pin moved by a rounding error is the same leg.
    return (round(a[0], 4), round(a[1], 4), round(b[0], 4), round(b[1], 4), mode)


def _ask(a: tuple[float, float], b: tuple[float, float], mode: str) -> dict | None:
    costing = "pedestrian" if mode == "walk" else "auto"
    try:
        response = httpx.post(
            f"{settings.ROUTING_URL.strip().rstrip('/')}/route",
            json={
                "locations": [{"lat": a[0], "lon": a[1]}, {"lat": b[0], "lon": b[1]}],
                "costing": costing,
                "directions_options": {"directions_type": "none", "units": "kilometers"},
            },
            timeout=_TIMEOUT,
        )
        if response.status_code == 400:
            # Valhalla's "no path" (a pin off any road): a straight line, quietly.
            return None
        response.raise_for_status()
        trip = response.json()["trip"]
        shape: list[tuple[float, float]] = []
        for leg in trip["legs"]:
            shape.extend(decode_polyline6(leg["shape"]))
        summary = trip["summary"]
        return {
            "mode": mode,
            "coords": [[lat, lon] for lat, lon in shape],
            "distance_m": round(float(summary["length"]) * 1000),
            "duration_s": round(float(summary["time"])),
        }
    except Exception as e:
        logger.warning("Routing %s leg failed: %s", mode, e)
        return None


def leg(a: tuple[float, float], b: tuple[float, float]) -> dict | None:
    """The way from a to b, or None (no router, no path, router down)."""
    if not is_configured():
        return None
    mode = "walk" if straight_km(a, b) <= WALK_MAX_KM else "drive"
    key = _cache_key(a, b, mode)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _CACHE_TTL_SECONDS:
            return hit[1]
    result = _ask(a, b, mode)
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX_ENTRIES:
            _cache.pop(next(iter(_cache)))
        # A failure is not cached: the router may only be restarting.
        if result is not None:
            _cache[key] = (now, result)
    return result


def legs(points: list[tuple[float, float]]) -> list[dict | None]:
    """One entry per consecutive pair, in order; None where there is no way."""
    pairs = list(zip(points, points[1:]))
    if not pairs or not is_configured():
        return [None] * len(pairs)
    with ThreadPoolExecutor(max_workers=min(_MAX_PARALLEL, len(pairs))) as pool:
        return list(pool.map(lambda p: leg(*p), pairs))
