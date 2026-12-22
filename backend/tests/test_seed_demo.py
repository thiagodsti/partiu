"""scripts/seed_demo.py: the ongoing trip has to be on whenever the demo is open.

The demo is wiped and reseeded at 00, 06, 12 and 18 UTC, and the seed anchors
its dates on that day's UTC midnight. Between two resets the "Florianópolis"
trip must be under way — in the hotel's zone, which is how the Today screen
reads "today", and in any visitor's zone, which is how the trips list decides a
trip is on — and today there must have pinned places for the day map.

Loaded by path because scripts/ is not a package. Nothing is sent: only
`build_trips` is called.
"""

import importlib.util
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "seed_demo.py"
_spec = importlib.util.spec_from_file_location("seed_demo", _PATH)
assert _spec and _spec.loader
seed_demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_demo)

RESET_HOURS = (0, 6, 12, 18)
HOTEL_ZONE = ZoneInfo("America/Sao_Paulo")
# Visitors anywhere: the earliest and the latest offsets in use.
VISITOR_OFFSETS = [timedelta(hours=h) for h in (-12, -3, 0, 8, 14)]
# A few dates, including the turn of a year and of a month.
DAYS = [date(2026, 12, 31), date(2027, 2, 28), date(2027, 3, 1), date(2027, 7, 15)]


def _ongoing(now: datetime) -> dict:
    return next(t for t in seed_demo.build_trips(now) if t["name"] == "Florianópolis")


def _moments():
    """Every half hour between each reset and the next."""
    for day in DAYS:
        midnight = datetime(day.year, day.month, day.day, tzinfo=UTC)
        for hour in RESET_HOURS:
            reset = midnight + timedelta(hours=hour)
            for step in range(12):
                yield midnight, reset + timedelta(minutes=30 * step)


class TestTheOngoingTripIsAlwaysOn:
    def test_in_the_hotels_zone_today_is_a_day_with_pinned_places(self):
        for midnight, moment in _moments():
            trip = _ongoing(midnight)
            first = date.fromisoformat(trip["flights"][0]["departure_datetime"][:10])
            check_out = trip["stays"][0]["check_out"][0]
            today = moment.astimezone(HOTEL_ZONE).date()
            offset = (today - first).days
            assert 0 <= offset < check_out, (moment, offset)
            pinned = [
                i
                for i in trip["plan"]["items"]
                if i.get("day") == offset and i.get("lat") is not None and i.get("lon") is not None
            ]
            assert pinned, (moment, offset)

    def test_for_a_visitor_anywhere_the_trip_has_started_and_not_ended(self):
        for midnight, moment in _moments():
            trip = _ongoing(midnight)
            first = date.fromisoformat(trip["flights"][0]["departure_datetime"][:10])
            last = date.fromisoformat(trip["flights"][-1]["arrival_datetime"][:10])
            for offset in VISITOR_OFFSETS:
                local = (moment + offset).date()
                assert first <= local <= last, (moment, offset)

    def test_the_trip_starts_yesterday_whatever_the_reset_hour(self):
        midnight = datetime(2027, 3, 1, tzinfo=UTC)
        trip = _ongoing(midnight)
        assert trip["flights"][0]["departure_datetime"].startswith("2027-02-28")
