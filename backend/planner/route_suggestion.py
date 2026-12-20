"""A route proposed from what is already booked, for a trip whose route is empty.

The organizer's route (``trip_plan_stops``) is typed by hand, yet the stays and
the flights usually say already where each night is spent: a Lisbon stopover
hotel, then three weeks at an address in Florianópolis. This works the route out
night by night and hands it back as a **proposal**; nothing is written until the
traveller accepts it on the page, which then creates the stops one by one.

Each night is placed in this order:

1. **A stay** covering it (check-in night up to the night before check-out).
   Its city is the city of the nearest airport with scheduled service, within
   ``_CITY_RADIUS_KM``, from the local airports table — no geocoder call, so
   opening the organizer never reaches a third-party service. A stay with no
   airport in range keeps its own name, and a stay without coordinates says
   nothing about where it is, so it is left out.
2. **The flights**, for nights no stay covers: between an arrival and the next
   departure the traveller is at the arrival airport's city, unless that is
   where the trip started (home). Home is a place, not an airport: an arrival
   in the same city as the first departure, or at an airport within
   ``_CITY_RADIUS_KM`` of it (out from JFK, back through Newark), is home too.
   A connection on the same day spends no night.

Consecutive nights in the same city become one stop, from the first night to the
morning after the last. A night nothing accounts for breaks the run, so two
stops in one city with an unknown night between stay two stops.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

_CITY_RADIUS_KM = 60.0


@dataclass(frozen=True)
class City:
    name: str
    country_code: str | None
    lat: float | None
    lon: float | None
    # A stay with no airport city in range stands for its own spot, not a city:
    # two cabins both called "Cabin" are two places.
    pinned: bool = False

    @property
    def key(self) -> tuple:
        base = (self.name.casefold(), (self.country_code or "").upper() or None)
        if self.pinned and self.lat is not None and self.lon is not None:
            return (*base, round(self.lat, 3), round(self.lon, 3))
        return base


@dataclass(frozen=True)
class StayNights:
    """What the proposal needs from a stay."""

    name: str
    lat: float | None
    lon: float | None
    country_code: str | None
    check_in_date: str
    check_out_date: str


@dataclass(frozen=True)
class FlightLeg:
    """What the proposal needs from a flight."""

    departure_airport: str
    arrival_airport: str
    departure_datetime: str | None
    arrival_datetime: str | None
    departure_timezone: str | None
    arrival_timezone: str | None


def _local_date(instant: str | None, tz_name: str | None) -> date | None:
    if not instant:
        return None
    try:
        dt = datetime.fromisoformat(instant)
    except ValueError:
        return None
    if dt.tzinfo is not None and tz_name:
        try:
            dt = dt.astimezone(ZoneInfo(tz_name))
        except (KeyError, ValueError):
            pass
    return dt.date()


def _nights(start: date, end: date):
    d = start
    while d < end:
        yield d
        d += timedelta(days=1)


def propose_route(
    stays: list[StayNights],
    flights: list[FlightLeg],
    city_near: Callable[[float, float], City | None],
    city_of_airport: Callable[[str], City | None],
    max_stop_days: int = 365,
) -> list[dict]:
    """The proposed stops, in date order: name, lat, lon, country_code, start_date, end_date.

    A run longer than ``max_stop_days`` (the planner's limit on one stop) is
    split, so accepting the proposal never asks for a stop the planner refuses."""
    nights: dict[date, City] = {}

    for s in sorted(stays, key=lambda x: x.check_in_date):
        if s.lat is None or s.lon is None:
            continue
        city = city_near(s.lat, s.lon) or City(s.name, s.country_code, s.lat, s.lon, pinned=True)
        try:
            start, end = date.fromisoformat(s.check_in_date), date.fromisoformat(s.check_out_date)
        except ValueError:
            continue
        for d in _nights(start, end):
            nights.setdefault(d, city)

    dated = sorted(
        (f for f in flights if f.departure_datetime), key=lambda f: f.departure_datetime or ""
    )
    if dated:
        home_iata = dated[0].departure_airport
        home = city_of_airport(home_iata)
        for arriving, leaving in zip(dated, dated[1:], strict=False):
            if arriving.arrival_airport == home_iata:
                continue
            start = _local_date(arriving.arrival_datetime, arriving.arrival_timezone)
            end = _local_date(leaving.departure_datetime, leaving.departure_timezone)
            if start is None or end is None or end <= start:
                continue
            city = city_of_airport(arriving.arrival_airport)
            if city is None or (home is not None and _same_place(city, home)):
                continue
            for d in _nights(start, end):
                nights.setdefault(d, city)

    stops: list[dict] = []
    current: City | None = None
    for d in sorted(nights):
        city = nights[d]
        last = stops[-1] if stops else None
        if (
            last is not None
            and current is not None
            and current.key == city.key
            and last["end_date"] == d.isoformat()
            and (d - date.fromisoformat(last["start_date"])).days < max_stop_days
        ):
            last["end_date"] = (d + timedelta(days=1)).isoformat()
            continue
        current = city
        stops.append(
            {
                "name": city.name,
                "lat": city.lat,
                "lon": city.lon,
                "country_code": city.country_code,
                "start_date": d.isoformat(),
                "end_date": (d + timedelta(days=1)).isoformat(),
            }
        )
    return stops


def _same_place(a: City, b: City) -> bool:
    """One city, or two airports close enough to serve the same one."""
    if a.key == b.key:
        return True
    if None in (a.lat, a.lon, b.lat, b.lon):
        return False
    return distance_km(a.lat, a.lon, b.lat, b.lon) <= _CITY_RADIUS_KM  # type: ignore[arg-type]


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine)."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearest_city(
    lat: float, lon: float, airports: list[dict], radius_km: float = _CITY_RADIUS_KM
) -> City | None:
    """The city of the nearest airport in ``airports`` within ``radius_km``.

    ``airports`` rows carry city_name, country_code, latitude, longitude. Only
    airports with a city name count; the caller passes the ones with scheduled
    service, so an airfield named after a village does not rename a city.
    """
    best: tuple[float, dict] | None = None
    for a in airports:
        if not a.get("city_name") or a.get("latitude") is None or a.get("longitude") is None:
            continue
        km = distance_km(lat, lon, a["latitude"], a["longitude"])
        if km <= radius_km and (best is None or km < best[0]):
            best = (km, a)
    if best is None:
        return None
    a = best[1]
    return City(a["city_name"], a.get("country_code"), a["latitude"], a["longitude"])
