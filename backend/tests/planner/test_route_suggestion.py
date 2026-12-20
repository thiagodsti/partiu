"""The route proposed from stays and flights (planner/route_suggestion.py)."""

from backend.planner.route_suggestion import (
    City,
    FlightLeg,
    StayNights,
    nearest_city,
    propose_route,
)

LISBON = City("Lisbon", "PT", 38.78, -9.13)
FLORIPA = City("Florianópolis", "BR", -27.67, -48.55)
PORTO = City("Porto", "PT", 41.24, -8.68)
AIRPORT_CITY = {
    "LIS": LISBON,
    "FLN": FLORIPA,
    "OPO": PORTO,
    "GRU": City("São Paulo", "BR", -23.43, -46.47),
    "JFK": City("New York", "US", 40.64, -73.78),
    "LGA": City("New York", "US", 40.78, -73.87),
    "EWR": City("Newark", "US", 40.69, -74.17),
}


def _near(lat: float, lon: float) -> City | None:
    for c in (LISBON, FLORIPA, PORTO):
        if abs(c.lat - lat) < 0.5 and abs(c.lon - lon) < 0.5:  # type: ignore[operator]
            return c
    return None


def _airport(iata: str) -> City | None:
    return AIRPORT_CITY.get(iata)


def _stay(name, lat, lon, check_in, check_out, country="PT") -> StayNights:
    return StayNights(name, lat, lon, country, check_in, check_out)


def _flight(dep, arr, dep_at, arr_at, dep_tz="UTC", arr_tz="UTC") -> FlightLeg:
    return FlightLeg(dep, arr, dep_at, arr_at, dep_tz, arr_tz)


def _route(stops):
    return [(s["name"], s["start_date"], s["end_date"]) for s in stops]


# Stockholm → Lisbon (one night, B&B) → Florianópolis (parents' house) → home.
FLOATING_TRIP = [
    _flight(
        "ARN",
        "LIS",
        "2026-12-22T13:20:00+00:00",
        "2026-12-22T17:00:00+00:00",
        "Europe/Stockholm",
        "Europe/Lisbon",
    ),
    _flight(
        "LIS",
        "FLN",
        "2026-12-23T11:05:00+00:00",
        "2026-12-23T20:00:00+00:00",
        "Europe/Lisbon",
        "America/Sao_Paulo",
    ),
    _flight(
        "FLN",
        "GRU",
        "2027-01-15T14:15:00+00:00",
        "2027-01-15T15:30:00+00:00",
        "America/Sao_Paulo",
        "America/Sao_Paulo",
    ),
    _flight(
        "GRU",
        "LIS",
        "2027-01-15T19:20:00+00:00",
        "2027-01-16T06:00:00+00:00",
        "America/Sao_Paulo",
        "Europe/Lisbon",
    ),
    _flight(
        "LIS",
        "ARN",
        "2027-01-16T08:05:00+00:00",
        "2027-01-16T13:00:00+00:00",
        "Europe/Lisbon",
        "Europe/Stockholm",
    ),
]


class TestStays:
    def test_each_stay_becomes_a_stop_in_its_city(self):
        stays = [
            _stay("B&B Lisboa Aeroporto", 38.79, -9.12, "2026-12-22", "2026-12-23"),
            _stay("Rua Joe Collaço, 902", -27.59, -48.51, "2026-12-23", "2027-01-15", "BR"),
        ]
        assert _route(propose_route(stays, [], _near, _airport)) == [
            ("Lisbon", "2026-12-22", "2026-12-23"),
            ("Florianópolis", "2026-12-23", "2027-01-15"),
        ]

    def test_back_to_back_stays_in_one_city_are_one_stop(self):
        stays = [
            _stay("Hotel A", 41.15, -8.61, "2027-05-01", "2027-05-03"),
            _stay("Hotel B", 41.16, -8.62, "2027-05-03", "2027-05-05"),
        ]
        assert _route(propose_route(stays, [], _near, _airport)) == [
            ("Porto", "2027-05-01", "2027-05-05")
        ]

    def test_a_stay_without_coordinates_is_left_out(self):
        stays = [_stay("Somewhere typed by hand", None, None, "2027-05-01", "2027-05-03")]
        assert propose_route(stays, [], _near, _airport) == []

    def test_a_stay_far_from_any_airport_keeps_its_own_name(self):
        stays = [_stay("Cabin in the woods", 62.0, 15.0, "2027-05-01", "2027-05-03", "SE")]
        (stop,) = propose_route(stays, [], _near, _airport)
        assert (stop["name"], stop["country_code"], stop["lat"]) == (
            "Cabin in the woods",
            "SE",
            62.0,
        )

    def test_the_same_city_with_an_unknown_night_between_is_two_stops(self):
        stays = [
            _stay("Hotel A", 41.15, -8.61, "2027-05-01", "2027-05-02"),
            _stay("Hotel B", 41.16, -8.62, "2027-05-03", "2027-05-04"),
        ]
        assert len(propose_route(stays, [], _near, _airport)) == 2


class TestLimits:
    def test_two_remote_stays_with_one_name_stay_two_stops(self):
        # No airport near either cabin: they are told apart by where they are.
        stays = [
            _stay("Cabin", 61.0, 14.0, "2027-07-01", "2027-07-04", "SE"),
            _stay("Cabin", 63.0, 16.0, "2027-07-04", "2027-07-06", "SE"),
        ]
        assert _route(propose_route(stays, [], _near, _airport)) == [
            ("Cabin", "2027-07-01", "2027-07-04"),
            ("Cabin", "2027-07-04", "2027-07-06"),
        ]

    def test_a_run_longer_than_a_stop_may_be_is_split(self):
        stays = [_stay("Flat", 38.72, -9.14, "2027-01-01", "2027-01-11")]
        assert _route(propose_route(stays, [], _near, _airport, max_stop_days=7)) == [
            ("Lisbon", "2027-01-01", "2027-01-08"),
            ("Lisbon", "2027-01-08", "2027-01-11"),
        ]


class TestFlights:
    def test_a_flights_only_trip_gets_the_cities_between_flights(self):
        assert _route(propose_route([], FLOATING_TRIP, _near, _airport)) == [
            ("Lisbon", "2026-12-22", "2026-12-23"),
            ("Florianópolis", "2026-12-23", "2027-01-15"),
        ]

    def test_a_same_day_connection_spends_no_night(self):
        stops = propose_route([], FLOATING_TRIP, _near, _airport)
        assert "São Paulo" not in [s["name"] for s in stops]

    def test_home_is_never_a_stop(self):
        round_trip = [
            _flight("LIS", "OPO", "2027-05-01T08:00:00+00:00", "2027-05-01T09:00:00+00:00"),
            _flight("OPO", "LIS", "2027-05-04T08:00:00+00:00", "2027-05-04T09:00:00+00:00"),
            _flight("LIS", "OPO", "2027-05-10T08:00:00+00:00", "2027-05-10T09:00:00+00:00"),
        ]
        assert [s["name"] for s in propose_route([], round_trip, _near, _airport)] == ["Porto"]

    def test_home_is_the_city_not_the_airport(self):
        # Out from JFK, home through LaGuardia mid-trip, out again: no New York stop.
        legs = [
            _flight("JFK", "LIS", "2027-05-01T22:00:00+00:00", "2027-05-02T09:00:00+00:00"),
            _flight("LIS", "LGA", "2027-05-05T10:00:00+00:00", "2027-05-05T18:00:00+00:00"),
            _flight("LGA", "OPO", "2027-05-09T22:00:00+00:00", "2027-05-10T09:00:00+00:00"),
            _flight("OPO", "JFK", "2027-05-12T10:00:00+00:00", "2027-05-12T18:00:00+00:00"),
        ]
        assert [s["name"] for s in propose_route([], legs, _near, _airport)] == ["Lisbon", "Porto"]

    def test_an_airport_near_home_counts_as_home(self):
        # Newark is its own city in the airports table, 33 km from JFK.
        legs = [
            _flight("JFK", "LIS", "2027-05-01T22:00:00+00:00", "2027-05-02T09:00:00+00:00"),
            _flight("LIS", "EWR", "2027-05-05T10:00:00+00:00", "2027-05-05T18:00:00+00:00"),
            _flight("EWR", "OPO", "2027-05-09T22:00:00+00:00", "2027-05-10T09:00:00+00:00"),
        ]
        assert [s["name"] for s in propose_route([], legs, _near, _airport)] == ["Lisbon"]

    def test_local_dates_follow_the_airport_time_zone(self):
        # Lands in São Paulo at 01:30 UTC on the 2nd: still the 1st there.
        legs = [
            _flight(
                "LIS",
                "GRU",
                "2027-05-01T15:00:00+00:00",
                "2027-05-02T01:30:00+00:00",
                "Europe/Lisbon",
                "America/Sao_Paulo",
            ),
            _flight(
                "GRU",
                "LIS",
                "2027-05-05T20:00:00+00:00",
                "2027-05-06T08:00:00+00:00",
                "America/Sao_Paulo",
                "Europe/Lisbon",
            ),
        ]
        assert _route(propose_route([], legs, _near, _airport)) == [
            ("São Paulo", "2027-05-01", "2027-05-05")
        ]


class TestStaysAndFlights:
    def test_a_stay_wins_over_the_flights_for_its_nights(self):
        # Flights put the traveller in Florianópolis; a two-night stay in Porto
        # (booked separately, no flight) is where those nights are spent.
        stays = [_stay("Porto hotel", 41.15, -8.61, "2026-12-30", "2027-01-01")]
        assert _route(propose_route(stays, FLOATING_TRIP, _near, _airport)) == [
            ("Lisbon", "2026-12-22", "2026-12-23"),
            ("Florianópolis", "2026-12-23", "2026-12-30"),
            ("Porto", "2026-12-30", "2027-01-01"),
            ("Florianópolis", "2027-01-01", "2027-01-15"),
        ]


class TestNearestCity:
    AIRPORTS = [
        {"city_name": "Lisbon", "country_code": "PT", "latitude": 38.78, "longitude": -9.13},
        {"city_name": "Porto", "country_code": "PT", "latitude": 41.24, "longitude": -8.68},
        {"city_name": None, "country_code": "PT", "latitude": 38.70, "longitude": -9.20},
    ]

    def test_the_closest_airport_city_within_range(self):
        city = nearest_city(38.72, -9.14, self.AIRPORTS)
        assert city is not None and city.name == "Lisbon"

    def test_nothing_out_of_range(self):
        assert nearest_city(40.0, -8.0, self.AIRPORTS, radius_km=60) is None
