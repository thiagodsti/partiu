#!/usr/bin/env python3
"""
Demo seed script for Partiu.

Creates a demo admin user and pre-loads two trips with flights
at dates relative to today, so the demo always looks current:

  - "Rio Weekend"        — 3 weeks in the past   (Brazilian-centric, LATAM + Azul)
  - "European Tour"      — 8 weeks in the past    (International, LATAM / BA / SAS / Finnair)
  - "Rio de Janeiro"     — departing in ~10 days  (Brazilian-centric, Azul + LATAM)
  - "Lisbon & Oslo"      — departing in ~5 weeks  (International, TAP / Norwegian / LATAM),
                            with two stays and a filled-in trip planner
  - "Florianópolis"      — under way (started yesterday), so the Today screen
                            has a trip to show: a stay and pinned places on
                            every day, for the day map and its street directions

Usage:
    python scripts/seed_demo.py                        # defaults to http://localhost:8000
    python scripts/seed_demo.py http://my-app.fly.dev
"""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta

BASE_URL = (
    sys.argv[1].rstrip("/")
    if len(sys.argv) > 1
    else os.environ.get("SEED_BASE_URL", "http://localhost:8000").rstrip("/")
)

# The same pair the login page publishes when DEMO_MODE is on (see
# backend/config.py). Read from the environment so the advertised credentials
# and the seeded account cannot drift apart.
DEMO_USERNAME = os.environ.get("DEMO_USERNAME", "demo")
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "demo1234")

# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

# Manually track the session cookie so it works over plain HTTP even when the
# server sets Secure cookies (Python's CookieJar drops Secure cookies on http://).
_session_cookie: str | None = None


def _req(method: str, path: str, body: dict | None = None) -> dict:
    global _session_cookie
    url = BASE_URL + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if _session_cookie:
        req.add_header("Cookie", f"session={_session_cookie}")
    try:
        with urllib.request.urlopen(req) as resp:
            for header, value in resp.headers.items():
                if header.lower() == "set-cookie" and "session=" in value:
                    for part in value.split(";"):
                        part = part.strip()
                        if part.startswith("session="):
                            _session_cookie = part[len("session=") :]
                            break
            raw = resp.read()
            return json.loads(raw) if raw else {}  # 204 No Content
    except urllib.error.HTTPError as e:
        text = e.read().decode()
        # 409 on setup/duplicate is expected — not an error
        if e.code == 409:
            return {"_status": 409, "_body": text}
        print(f"  HTTP {e.code} {method} {path}: {text}")
        raise


def get(path: str) -> dict:
    return _req("GET", path)


def post(path: str, body: dict | None = None) -> dict:
    return _req("POST", path, body)


def put(path: str, body: dict | None = None) -> dict:
    return _req("PUT", path, body)


# ---------------------------------------------------------------------------
# Date helpers — all times in UTC, realistic local flight hours
# ---------------------------------------------------------------------------


def dt(base: datetime, *, days: int = 0, hours: int = 0, minutes: int = 0) -> str:
    """Return an ISO-8601 string offset from base."""
    return (base + timedelta(days=days, hours=hours, minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------


def build_trips(now: datetime) -> list[dict]:
    """
    Build trip + flight definitions relative to `now`.
    Each trip dict has: name, note, flights[]
    Each flight dict matches FlightCreate fields.
    """

    # Anchor dates
    past_short = now - timedelta(weeks=3)  # Rio Weekend start
    past_long = now - timedelta(weeks=8)  # European Tour start
    future_short = now + timedelta(days=10)  # Upcoming Rio
    future_long = now + timedelta(weeks=5)  # Upcoming Lisbon & Oslo
    # Started yesterday and ends in four days, so whichever day a visitor
    # arrives between two resets (and in whichever zone) the trip is on.
    ongoing = now - timedelta(days=1)  # Florianópolis, under way

    return [
        # ------------------------------------------------------------------ #
        # 1. Rio Weekend — 3 weeks ago, Brazilian-centric                     #
        # ------------------------------------------------------------------ #
        {
            "name": "Rio Weekend",
            "note": "Quick escape to Rio — samba, sun, and caipirinhas.",
            "expenses": [
                {"description": "Flights (LATAM + Azul)", "amount": 680.00, "currency": "BRL"},
                {"description": "Hotel (2 nights)", "amount": 950.00, "currency": "BRL"},
                {"description": "Food & drinks", "amount": 420.00, "currency": "BRL"},
                {"description": "Uber / transport", "amount": 180.00, "currency": "BRL"},
                {"description": "Lapa nightlife", "amount": 210.00, "currency": "BRL"},
            ],
            "flights": [
                {
                    "flight_number": "LA3456",
                    "airline_name": "LATAM Airlines",
                    "airline_code": "LA",
                    "departure_airport": "GRU",
                    "arrival_airport": "GIG",
                    "departure_datetime": dt(past_short, hours=7),
                    "arrival_datetime": dt(past_short, hours=8, minutes=10),
                    "booking_reference": "LTRW21",
                    "seat": "12A",
                    "cabin_class": "Economy",
                    "departure_terminal": "3",
                    "arrival_terminal": "2",
                },
                {
                    "flight_number": "AD4788",
                    "airline_name": "Azul Brazilian Airlines",
                    "airline_code": "AD",
                    "departure_airport": "GIG",
                    "arrival_airport": "GRU",
                    "departure_datetime": dt(past_short, days=3, hours=18),
                    "arrival_datetime": dt(past_short, days=3, hours=19, minutes=15),
                    "booking_reference": "AZRW21",
                    "seat": "22F",
                    "cabin_class": "Economy",
                },
            ],
        },
        # ------------------------------------------------------------------ #
        # 2. European Tour — 8 weeks ago, international                       #
        # ------------------------------------------------------------------ #
        {
            "name": "European Tour",
            "note": "São Paulo → London → Paris → Stockholm → Helsinki → home.",
            "expenses": [
                {"description": "Intercontinental flights", "amount": 4850.00, "currency": "BRL"},
                {"description": "London hotel (3 nights)", "amount": 480.00, "currency": "GBP"},
                {"description": "Food & pubs London", "amount": 195.00, "currency": "GBP"},
                {"description": "Paris hotel (3 nights)", "amount": 420.00, "currency": "EUR"},
                {"description": "Food & bistros Paris", "amount": 230.00, "currency": "EUR"},
                {"description": "Louvre + Eiffel Tower", "amount": 65.00, "currency": "EUR"},
                {"description": "Stockholm hotel (3 nights)", "amount": 4200.00, "currency": "SEK"},
                {"description": "Metro & tunnelbana", "amount": 680.00, "currency": "SEK"},
                {"description": "Helsinki hotel (2 nights)", "amount": 280.00, "currency": "EUR"},
                {"description": "Food & sauna evening", "amount": 110.00, "currency": "EUR"},
            ],
            "flights": [
                {
                    "flight_number": "LA8084",
                    "airline_name": "LATAM Airlines",
                    "airline_code": "LA",
                    "departure_airport": "GRU",
                    "arrival_airport": "LHR",
                    "departure_datetime": dt(past_long, hours=22, minutes=30),
                    "arrival_datetime": dt(past_long, days=1, hours=14),
                    "booking_reference": "LTEU84",
                    "seat": "34C",
                    "cabin_class": "Economy",
                    "departure_terminal": "3",
                    "arrival_terminal": "2",
                },
                {
                    "flight_number": "BA304",
                    "airline_name": "British Airways",
                    "airline_code": "BA",
                    "departure_airport": "LHR",
                    "arrival_airport": "CDG",
                    "departure_datetime": dt(past_long, days=4, hours=10, minutes=15),
                    "arrival_datetime": dt(past_long, days=4, hours=12, minutes=35),
                    "booking_reference": "BAEU04",
                    "seat": "15D",
                    "cabin_class": "Economy",
                    "departure_terminal": "5",
                    "arrival_terminal": "2E",
                },
                {
                    "flight_number": "SK2617",
                    "airline_name": "SAS Scandinavian Airlines",
                    "airline_code": "SK",
                    "departure_airport": "CDG",
                    "arrival_airport": "ARN",
                    "departure_datetime": dt(past_long, days=7, hours=8),
                    "arrival_datetime": dt(past_long, days=7, hours=10, minutes=35),
                    "booking_reference": "SKEU17",
                    "seat": "8A",
                    "cabin_class": "Economy",
                },
                {
                    "flight_number": "AY1395",
                    "airline_name": "Finnair",
                    "airline_code": "AY",
                    "departure_airport": "ARN",
                    "arrival_airport": "HEL",
                    "departure_datetime": dt(past_long, days=10, hours=16, minutes=45),
                    "arrival_datetime": dt(past_long, days=10, hours=18),
                    "booking_reference": "AYEU95",
                    "seat": "11B",
                    "cabin_class": "Economy",
                },
                {
                    "flight_number": "AY53",
                    "airline_name": "Finnair",
                    "airline_code": "AY",
                    "departure_airport": "HEL",
                    "arrival_airport": "GRU",
                    "departure_datetime": dt(past_long, days=12, hours=15, minutes=30),
                    "arrival_datetime": dt(past_long, days=13, hours=5),
                    "booking_reference": "AYEU53",
                    "seat": "42K",
                    "cabin_class": "Economy",
                    "departure_terminal": "2",
                },
            ],
        },
        # ------------------------------------------------------------------ #
        # 3. Rio de Janeiro — upcoming in ~10 days, Brazilian-centric         #
        # ------------------------------------------------------------------ #
        {
            "name": "Rio de Janeiro",
            "note": "Long weekend in Rio — beach, sunset at Arpoador.",
            "expenses": [
                {"description": "Flights (Azul + LATAM)", "amount": 720.00, "currency": "BRL"},
                {"description": "Hotel (3 nights)", "amount": 1200.00, "currency": "BRL"},
            ],
            "flights": [
                {
                    "flight_number": "AD2231",
                    "airline_name": "Azul Brazilian Airlines",
                    "airline_code": "AD",
                    "departure_airport": "GRU",
                    "arrival_airport": "GIG",
                    "departure_datetime": dt(future_short, hours=6, minutes=45),
                    "arrival_datetime": dt(future_short, hours=7, minutes=55),
                    "booking_reference": "AZRJ31",
                    "seat": "5F",
                    "cabin_class": "Economy",
                    "departure_terminal": "3",
                },
                {
                    "flight_number": "LA3501",
                    "airline_name": "LATAM Airlines",
                    "airline_code": "LA",
                    "departure_airport": "GIG",
                    "arrival_airport": "GRU",
                    "departure_datetime": dt(future_short, days=4, hours=20),
                    "arrival_datetime": dt(future_short, days=4, hours=21, minutes=15),
                    "booking_reference": "LTRJ01",
                    "seat": "18C",
                    "cabin_class": "Economy",
                },
            ],
        },
        # ------------------------------------------------------------------ #
        # 4. Lisbon & Oslo — upcoming in ~5 weeks, international              #
        # ------------------------------------------------------------------ #
        {
            "name": "Lisbon & Oslo",
            "note": "TAP to Lisbon, then up to Oslo — fjords and bacalhau.",
            "expenses": [
                {
                    "description": "Flights (TAP + Norwegian + LATAM)",
                    "amount": 5200.00,
                    "currency": "BRL",
                },
                {"description": "Lisbon hotel (3 nights)", "amount": 390.00, "currency": "EUR"},
                {"description": "Food & wine Lisbon", "amount": 280.00, "currency": "EUR"},
                {"description": "Sintra day trip", "amount": 75.00, "currency": "EUR"},
                {"description": "Oslo hotel (5 nights)", "amount": 8500.00, "currency": "NOK"},
                {"description": "Food & restaurants Oslo", "amount": 2200.00, "currency": "NOK"},
                {"description": "Fjord cruise", "amount": 1100.00, "currency": "NOK"},
            ],
            "flights": [
                {
                    "flight_number": "TP042",
                    "airline_name": "TAP Air Portugal",
                    "airline_code": "TP",
                    "departure_airport": "GRU",
                    "arrival_airport": "LIS",
                    "departure_datetime": dt(future_long, hours=21, minutes=55),
                    "arrival_datetime": dt(future_long, days=1, hours=11, minutes=30),
                    "booking_reference": "TPLO42",
                    "seat": "24A",
                    "cabin_class": "Economy",
                    "departure_terminal": "3",
                    "arrival_terminal": "1",
                },
                {
                    "flight_number": "TP954",
                    "airline_name": "TAP Air Portugal",
                    "airline_code": "TP",
                    "departure_airport": "LIS",
                    "arrival_airport": "OSL",
                    "departure_datetime": dt(future_long, days=4, hours=9, minutes=20),
                    "arrival_datetime": dt(future_long, days=4, hours=13, minutes=15),
                    "booking_reference": "TPLO54",
                    "seat": "31D",
                    "cabin_class": "Economy",
                    "departure_terminal": "1",
                },
                {
                    "flight_number": "DY651",
                    "airline_name": "Norwegian Air Shuttle",
                    "airline_code": "DY",
                    "departure_airport": "OSL",
                    "arrival_airport": "LGW",
                    "departure_datetime": dt(future_long, days=9, hours=7, minutes=10),
                    "arrival_datetime": dt(future_long, days=9, hours=9, minutes=20),
                    "booking_reference": "DYLO51",
                    "seat": "4B",
                    "cabin_class": "Economy",
                },
                {
                    "flight_number": "LA8083",
                    "airline_name": "LATAM Airlines",
                    "airline_code": "LA",
                    "departure_airport": "LHR",
                    "arrival_airport": "GRU",
                    "departure_datetime": dt(future_long, days=10, hours=12, minutes=45),
                    "arrival_datetime": dt(future_long, days=11, hours=3, minutes=30),
                    "booking_reference": "LTLO83",
                    "seat": "29F",
                    "cabin_class": "Economy",
                    "departure_terminal": "2",
                    "arrival_terminal": "3",
                },
            ],
            # The trip planner's rows, so the demo's planner is not an empty
            # board. Days are offsets from the trip's first day.
            "stays": [
                {
                    "kind": "hotel",
                    "place": {
                        "name": "Memmo Alfama",
                        "address": "Travessa das Merceeiras 27, Lisboa",
                        "lat": 38.7105,
                        "lon": -9.1318,
                        "country_code": "PT",
                    },
                    "check_in": (1, "14:00"),
                    "check_out": (4, "07:00"),
                },
                {
                    "kind": "airbnb",
                    "place": {
                        "name": "Grünerløkka loft",
                        "address": "Thorvald Meyers gate 40, Oslo",
                        "lat": 59.9226,
                        "lon": 10.7590,
                        "country_code": "NO",
                    },
                    "check_in": (4, "15:00"),
                    "check_out": (9, "05:00"),
                },
            ],
            "plan": {
                "stops": [
                    {
                        "name": "Lisbon",
                        "lat": 38.7223,
                        "lon": -9.1393,
                        "country_code": "PT",
                        "start": 1,
                        "end": 4,
                    },
                    {
                        "name": "Oslo",
                        "lat": 59.9139,
                        "lon": 10.7522,
                        "country_code": "NO",
                        "start": 4,
                        "end": 9,
                    },
                    {
                        "name": "London",
                        "lat": 51.5072,
                        "lon": -0.1276,
                        "country_code": "GB",
                        "start": 9,
                        "end": 10,
                    },
                ],
                "items": [
                    {
                        "title": "Tram 28 through Alfama",
                        "day": 1,
                        "time": "16:30",
                        "status": "todo",
                        "place_name": "Largo das Portas do Sol",
                        "lat": 38.7123,
                        "lon": -9.1306,
                    },
                    {
                        "title": "Pastéis de Belém",
                        "day": 2,
                        "time": "10:00",
                        "status": "todo",
                        "place_name": "Pastéis de Belém",
                        "lat": 38.6975,
                        "lon": -9.2032,
                    },
                    {
                        "title": "Jerónimos Monastery",
                        "day": 2,
                        "time": "11:30",
                        "status": "booked",
                        "place_name": "Mosteiro dos Jerónimos",
                        "lat": 38.6979,
                        "lon": -9.2068,
                    },
                    {
                        "title": "Sintra day trip",
                        "day": 3,
                        "time": "09:00",
                        "status": "booked",
                        "place_name": "Palácio da Pena",
                        "lat": 38.7876,
                        "lon": -9.3906,
                    },
                    {"title": "Fado dinner", "day": 3, "time": "20:30", "status": "idea"},
                    {
                        "title": "Opera House roof walk",
                        "day": 5,
                        "time": "10:00",
                        "status": "todo",
                        "place_name": "Oslo Opera House",
                        "lat": 59.9075,
                        "lon": 10.7531,
                    },
                    {
                        "title": "Munch Museum",
                        "day": 5,
                        "time": "13:00",
                        "status": "booked",
                        "place_name": "MUNCH",
                        "lat": 59.9059,
                        "lon": 10.7550,
                    },
                    {
                        "title": "Fjord cruise",
                        "day": 6,
                        "time": "11:00",
                        "status": "booked",
                        "place_name": "Aker Brygge",
                        "lat": 59.9105,
                        "lon": 10.7270,
                    },
                    {
                        "title": "Vigeland Park",
                        "day": 7,
                        "time": "10:00",
                        "status": "todo",
                        "place_name": "Vigelandsparken",
                        "lat": 59.9270,
                        "lon": 10.7006,
                    },
                    {
                        "title": "Sauna by the fjord",
                        "day": 8,
                        "status": "idea",
                        "place_name": "SALT",
                        "lat": 59.9071,
                        "lon": 10.7472,
                    },
                    # Unscheduled: a place to visit, and a bare idea.
                    {
                        "title": "LX Factory",
                        "status": "idea",
                        "place_name": "LX Factory",
                        "lat": 38.7033,
                        "lon": -9.1786,
                    },
                    {"title": "Try brunost and waffles", "status": "idea"},
                ],
                "tasks": [
                    {"text": "Buy Sintra palace tickets", "done": True},
                    {"text": "Book the fjord cruise", "done": True},
                    {"text": "Get an Oslo Pass", "done": False},
                    {"text": "Pack rain jackets", "done": False},
                ],
            },
        },
        # ------------------------------------------------------------------ #
        # 5. Florianópolis — under way, for the Today screen                 #
        # ------------------------------------------------------------------ #
        # Every day has pinned places, so Today shows the day map (and, where
        # ROUTING_URL is set, street directions between them: the demo's
        # Valhalla covers Brazil). Walks and drives are both in it.
        {
            "name": "Florianópolis",
            "note": "Island week: Lagoa, beaches and oysters.",
            "expenses": [
                {"description": "Flights (LATAM + Azul)", "amount": 940.00, "currency": "BRL"},
                {"description": "Hotel (4 nights)", "amount": 2100.00, "currency": "BRL"},
                {"description": "Oyster dinner", "amount": 260.00, "currency": "BRL"},
            ],
            "flights": [
                {
                    "flight_number": "LA3296",
                    "airline_name": "LATAM Airlines",
                    "airline_code": "LA",
                    "departure_airport": "GRU",
                    "arrival_airport": "FLN",
                    "departure_datetime": dt(ongoing, hours=8, minutes=10),
                    "arrival_datetime": dt(ongoing, hours=9, minutes=25),
                    "booking_reference": "LTFL22",
                    "seat": "12A",
                    "cabin_class": "Economy",
                    "departure_terminal": "2",
                },
                {
                    "flight_number": "AD4849",
                    "airline_name": "Azul Brazilian Airlines",
                    "airline_code": "AD",
                    "departure_airport": "FLN",
                    "arrival_airport": "VCP",
                    "departure_datetime": dt(ongoing, days=4, hours=18, minutes=40),
                    "arrival_datetime": dt(ongoing, days=4, hours=19, minutes=50),
                    "booking_reference": "AZFL48",
                    "seat": "7C",
                    "cabin_class": "Economy",
                },
            ],
            "stays": [
                {
                    "kind": "hotel",
                    "place": {
                        "name": "Hotel Boutique Quinta das Videiras",
                        "address": "Rua Afonso Luiz Borba 113, Lagoa da Conceição, Florianópolis",
                        "lat": -27.6040845,
                        "lon": -48.4660952,
                        "country_code": "BR",
                    },
                    "check_in": (0, "15:00"),
                    "check_out": (4, "11:00"),
                },
            ],
            "plan": {
                "stops": [
                    {
                        "name": "Florianópolis",
                        "lat": -27.5954,
                        "lon": -48.548,
                        "country_code": "BR",
                        "start": 0,
                        "end": 4,
                    },
                ],
                "items": [
                    {
                        "title": "Sunset at Santo Antônio de Lisboa",
                        "day": 0,
                        "time": "18:00",
                        "status": "todo",
                        "place_name": "Santo Antônio de Lisboa",
                        "lat": -27.5061508,
                        "lon": -48.5188698,
                    },
                    {"title": "Oyster dinner", "day": 0, "time": "20:00", "status": "todo"},
                    {
                        "title": "Mercado Público",
                        "day": 1,
                        "time": "09:00",
                        "status": "todo",
                        "place_name": "Mercado Público",
                        "lat": -27.5973289,
                        "lon": -48.55306,
                    },
                    {
                        "title": "Metropolitan Cathedral",
                        "day": 1,
                        "time": "10:30",
                        "status": "todo",
                        "place_name": "Catedral Metropolitana",
                        "lat": -27.5964453,
                        "lon": -48.5492633,
                    },
                    {
                        "title": "Hercílio Luz Bridge",
                        "day": 1,
                        "time": "11:30",
                        "status": "todo",
                        "place_name": "Hercílio Luz Bridge",
                        "lat": -27.5938202,
                        "lon": -48.5654433,
                    },
                    {
                        "title": "Walk around Lagoa da Conceição",
                        "day": 1,
                        "time": "14:00",
                        "status": "todo",
                        "place_name": "Lagoa da Conceição",
                        "lat": -27.5697194,
                        "lon": -48.4515809,
                    },
                    {
                        "title": "Joaquina beach",
                        "day": 1,
                        "time": "16:30",
                        "status": "todo",
                        "place_name": "Praia da Joaquina",
                        "lat": -27.6342805,
                        "lon": -48.4543517,
                    },
                    {"title": "Buy sunscreen", "day": 1, "status": "idea"},
                    {
                        "title": "Boat to Costa da Lagoa",
                        "day": 2,
                        "time": "09:00",
                        "status": "todo",
                        "place_name": "Costa da Lagoa",
                        "lat": -27.5431463,
                        "lon": -48.4609777,
                    },
                    {
                        "title": "Lunch at Costa da Lagoa",
                        "day": 2,
                        "time": "13:00",
                        "status": "todo",
                    },
                    {
                        "title": "Praia Mole",
                        "day": 2,
                        "time": "16:00",
                        "status": "todo",
                        "place_name": "Praia Mole",
                        "lat": -27.6021418,
                        "lon": -48.4329658,
                    },
                    {
                        "title": "São José da Ponta Grossa fortress",
                        "day": 3,
                        "time": "10:00",
                        "status": "todo",
                        "place_name": "Fortaleza de São José da Ponta Grossa",
                        "lat": -27.4315348,
                        "lon": -48.5178891,
                    },
                    {
                        "title": "Campeche beach",
                        "day": 3,
                        "time": "15:00",
                        "status": "todo",
                        "place_name": "Praia do Campeche",
                        "lat": -27.6859294,
                        "lon": -48.4804975,
                    },
                    {
                        "title": "Oysters in Ribeirão da Ilha",
                        "day": 4,
                        "time": "12:30",
                        "status": "todo",
                        "place_name": "Ostradamus",
                        "lat": -27.720099,
                        "lon": -48.564204,
                    },
                    {"title": "Lagoinha do Leste trail", "status": "idea"},
                ],
                "tasks": [
                    {"text": "Book the Costa da Lagoa boat", "done": True},
                    {"text": "Reserve the oyster dinner", "done": False},
                ],
            },
        },
    ]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    now = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    print(f"Seeding demo data against {BASE_URL} (reference date: {now.date()})")

    # 1. Create admin/demo user
    print("\n[1/3] Setting up demo user...")
    result = post("/api/auth/setup", {"username": DEMO_USERNAME, "password": DEMO_PASSWORD})
    if result.get("_status") == 409:
        print("  User already exists — logging in")
    else:
        print(f"  Created user: {result.get('username')}")
    # Always do an explicit login so we get a fresh session cookie.
    # (The setup response sets a Secure cookie which urllib drops over plain HTTP.)
    post("/api/auth/login", {"username": DEMO_USERNAME, "password": DEMO_PASSWORD})

    # 2. Check existing trips (idempotency — skip if already seeded)
    print("\n[2/3] Checking existing trips...")
    trips_resp = get("/api/trips")
    existing_names = {t["name"] for t in (trips_resp.get("trips") or [])}
    print(f"  Found {len(existing_names)} existing trip(s): {existing_names or '(none)'}")

    # 3. Create trips and flights
    print("\n[3/3] Creating trips and flights...")
    trips = build_trips(now)
    created = 0

    for trip_def in trips:
        name = trip_def["name"]
        if name in existing_names:
            print(f"  Skipping '{name}' (already exists)")
            continue

        trip = post("/api/trips", {"name": name})
        trip_id = trip["id"]
        print(f"  Created trip '{name}' (id={trip_id})")

        for flight_def in trip_def["flights"]:
            flight_def = {**flight_def, "trip_id": trip_id}
            flight = post("/api/flights", flight_def)
            print(
                f"    + {flight_def['flight_number']}  "
                f"{flight_def['departure_airport']} → {flight_def['arrival_airport']}  "
                f"{flight_def['departure_datetime'][:10]}"
            )
            _ = flight  # flight id available if needed

        # Add note if present
        if trip_def.get("note"):
            put(f"/api/trips/{trip_id}/note", {"note": trip_def["note"]})

        # Add expenses if present
        for expense in trip_def.get("expenses", []):
            post(f"/api/trips/{trip_id}/expenses", expense)
            print(
                f"    💰 {expense['description']}  {expense['amount']:,.2f} {expense['currency']}"
            )

        start = trip_def["flights"][0]["departure_datetime"][:10]
        day0 = datetime.fromisoformat(start)

        def on_day(offset: int, base: datetime = day0) -> str:
            return (base + timedelta(days=offset)).date().isoformat()

        for stay in trip_def.get("stays", []):
            (in_day, in_time), (out_day, out_time) = stay["check_in"], stay["check_out"]
            post(
                f"/api/trips/{trip_id}/stays",
                {
                    "kind": stay["kind"],
                    "place": stay["place"],
                    "check_in_datetime": f"{on_day(in_day)}T{in_time}",
                    "check_out_datetime": f"{on_day(out_day)}T{out_time}",
                },
            )
            print(f"    🛏  {stay['place']['name']}")

        plan = trip_def.get("plan") or {}
        for stop in plan.get("stops", []):
            post(
                f"/api/trips/{trip_id}/plan/stops",
                {
                    "name": stop["name"],
                    "lat": stop["lat"],
                    "lon": stop["lon"],
                    "country_code": stop["country_code"],
                    "start_date": on_day(stop["start"]),
                    "end_date": on_day(stop["end"]),
                },
            )
        for item in plan.get("items", []):
            body = {k: v for k, v in item.items() if k != "day"}
            if "day" in item:
                body["date"] = on_day(item["day"])
            post(f"/api/trips/{trip_id}/plan/items", body)
        for task in plan.get("tasks", []):
            created_task = post(f"/api/trips/{trip_id}/plan/tasks", {"text": task["text"]})
            if task.get("done") and created_task.get("id"):
                _req(
                    "PATCH", f"/api/trips/{trip_id}/plan/tasks/{created_task['id']}", {"done": True}
                )
        if plan:
            print(
                f"    🗺  plan: {len(plan.get('stops', []))} stops, "
                f"{len(plan.get('items', []))} items, {len(plan.get('tasks', []))} to-dos"
            )

        created += 1

    print(f"\nDone. Created {created} new trip(s).")


if __name__ == "__main__":
    main()
