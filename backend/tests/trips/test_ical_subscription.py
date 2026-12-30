"""Independent RFC parser checks for subscription calendars."""

from datetime import UTC, datetime

from icalendar import Calendar

from backend.database import db_conn
from backend.tests.segments.conftest import seed_trip, seed_user
from backend.tests.trips.test_ical_service import seed_flight
from backend.trips.ical_service import IcalService
from backend.trips.repository import TripRepository


class TestSubscriptionCalendar:
    def test_flight_is_utc_private_and_deterministic(self, test_db):
        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        seed_flight(
            test_db,
            trip_id,
            user,
            departure_datetime="2026-10-01T23:40:00-03:00",
            arrival_datetime="2026-10-02T08:20:00+02:00",
            booking_reference="SECRET",
        )
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            service = IcalService()
            text = service.render_calendar(conn, [trip, trip], "Férias, 東京", {"flights"})
            assert text == service.render_calendar(conn, [trip], "Férias, 東京", {"flights"})
            empty = service.render_calendar(conn, [trip], "Empty", set())
        cal = Calendar.from_ical(text)
        events = list(cal.walk("VEVENT"))
        assert len(events) == 1
        assert events[0].decoded("DTSTART") == datetime(2026, 10, 2, 2, 40, tzinfo=UTC)
        assert events[0].decoded("DTEND") == datetime(2026, 10, 2, 6, 20, tzinfo=UTC)
        assert "SECRET" not in text
        assert not list(cal.walk("VALARM"))
        assert not list(Calendar.from_ical(empty).walk("VEVENT"))
        assert "METHOD" not in cal
        assert all(len(line) <= 75 for line in text.encode().split(b"\r\n"))

    def test_planner_filters_and_floating_time(self, test_db):
        from backend.database import db_write

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        with db_write() as conn:
            for item_id, status, item_time in [
                ("booked", "booked", "10:15"),
                ("done", "done", None),
                ("idea", "idea", None),
                ("bad", "booked", "invalid"),
            ]:
                conn.execute(
                    """INSERT INTO trip_plan_items
                       (id, trip_id, date, time, title, notes, status, created_at, updated_at)
                       VALUES (?, ?, '2026-03-29', ?, ?, 'PRIVATE', ?, '2026-01-01', '2026-01-01')""",
                    (item_id, trip_id, item_time, item_id, status),
                )
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            text = IcalService().render_calendar(conn, [trip], "Trip", {"plan_items"})
        events = {str(event["SUMMARY"]): event for event in Calendar.from_ical(text).walk("VEVENT")}
        assert set(events) == {"booked", "done"}
        assert events["booked"].decoded("DTSTART") == datetime(2026, 3, 29, 10, 15)
        assert "DTEND" not in events["booked"]
        assert events["done"].decoded("DTEND").isoformat() == "2026-03-30"
        assert "PRIVATE" not in text

    def test_reservations_overview_and_cancellation(self, test_db):
        from backend.car_rentals.service import CarRentalService
        from backend.database import db_write
        from backend.segments.service import SegmentService
        from backend.stays.service import StayService
        from backend.tests.car_rentals.conftest import rental_payload
        from backend.tests.segments.conftest import segment_payload
        from backend.tests.stays.conftest import stay_payload

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        segment_id = SegmentService().create_segment(trip_id, user, segment_payload())
        stay_id = StayService().create_stay(trip_id, user, stay_payload())
        rental_id = CarRentalService().create_rental(trip_id, user, rental_payload())
        seed_flight(test_db, trip_id, user, status="cancelled")
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            text = IcalService().render_calendar(
                conn,
                [trip],
                "Trip",
                {"flights", "segments", "stays", "car_rentals", "trip_overview"},
            )
        events = {str(event["UID"]): event for event in Calendar.from_ical(text).walk("VEVENT")}
        assert f"{segment_id}@partiu" in events
        assert f"{stay_id}@partiu" in events
        assert f"{stay_id}-checkin@partiu" in events
        assert f"{stay_id}-checkout@partiu" in events
        assert f"{rental_id}-pickup@partiu" in events
        assert f"{rental_id}-dropoff@partiu" in events
        assert f"{trip_id}-span@partiu" in events
        assert any(str(event.get("STATUS")) == "CANCELLED" for event in events.values())
        assert not list(Calendar.from_ical(text).walk("VALARM"))
        with db_write() as conn:
            conn.execute(
                "UPDATE trip_segments SET operator = 'New operator', updated_at = '2027-01-01' WHERE id = ?",
                (segment_id,),
            )
        with db_conn() as conn:
            changed = IcalService().render_calendar(conn, [trip], "Trip", {"segments"})
        updated = list(Calendar.from_ical(changed).walk("VEVENT"))[0]
        assert str(updated["UID"]) == f"{segment_id}@partiu"
        assert updated.decoded("LAST-MODIFIED") == datetime(2027, 1, 1, tzinfo=UTC)
        new_trip_id = seed_trip(test_db, user)
        with db_write() as conn:
            conn.execute(
                "UPDATE trip_segments SET trip_id = ? WHERE id = ?", (new_trip_id, segment_id)
            )
        moved_trip = TripRepository().get_by_id(new_trip_id)
        with db_conn() as conn:
            moved = IcalService().render_calendar(
                conn, [moved_trip], "Different feed", {"segments"}
            )
        moved_event = list(Calendar.from_ical(moved).walk("VEVENT"))[0]
        assert moved_event["UID"] == updated["UID"]

    def test_overview_excludes_cancelled_and_uses_local_dates(self, test_db):
        from backend.database import db_write

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        seed_flight(
            test_db,
            trip_id,
            user,
            departure_datetime="2026-01-01T23:30:00+00:00",
            arrival_datetime="2026-01-02T03:00:00+00:00",
            departure_timezone="Europe/Paris",
            arrival_timezone="Europe/Paris",
        )
        seed_flight(
            test_db,
            trip_id,
            user,
            departure_datetime="2025-01-01T00:00:00+00:00",
            arrival_datetime="2025-01-02T00:00:00+00:00",
            status="cancelled",
        )
        with db_write() as conn:
            conn.execute(
                "UPDATE trips SET planned_start_date = '2026-01-02', planned_end_date = '2026-01-03' WHERE id = ?",
                (trip_id,),
            )
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            text = IcalService().render_calendar(conn, [trip], "Trip", {"trip_overview"})
        event = list(Calendar.from_ical(text).walk("VEVENT"))[0]
        assert event.decoded("DTSTART").isoformat() == "2026-01-02"
        assert event.decoded("DTEND").isoformat() == "2026-01-04"

    def test_overview_normalizes_mixed_dates_and_tracks_planner_edits(self, test_db):
        from backend.database import db_write

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        with db_write() as conn:
            conn.execute(
                """UPDATE trips SET planned_start_date = '20260102', planned_end_date = '2026-01-04',
                   created_at = '2026-01-01T00:00:00+00:00',
                   updated_at = '2026-01-02T01:00:00+02:00' WHERE id = ?""",
                (trip_id,),
            )
            conn.execute(
                """INSERT INTO trip_plan_items
                   (id, trip_id, date, title, status, created_at, updated_at)
                   VALUES ('overview-item', ?, '20260103', 'Plan', 'booked',
                           '2026-01-01T00:00:00+00:00', '2026-01-02T00:00:00+00:00')""",
                (trip_id,),
            )
        trip = TripRepository().get_by_id(trip_id)

        def render():
            with db_conn() as conn:
                return IcalService().render_calendar(conn, [trip], "Trip", {"trip_overview"})

        original = render()
        overview = list(Calendar.from_ical(original).walk("VEVENT"))[0]
        assert overview.decoded("DTSTART").strftime("%Y%m%d") == "20260102"
        assert overview.decoded("DTEND").strftime("%Y%m%d") == "20260105"
        assert overview.decoded("DTSTAMP") == datetime(2026, 1, 2, tzinfo=UTC)
        assert overview.decoded("LAST-MODIFIED") == datetime(2026, 1, 2, tzinfo=UTC)
        assert render() == original

        with db_write() as conn:
            conn.execute(
                "UPDATE trip_plan_items SET date = '2026-01-05', updated_at = '2026-01-03T12:30:00+00:00' WHERE id = 'overview-item'"
            )
        changed = render()
        overview = list(Calendar.from_ical(changed).walk("VEVENT"))[0]
        assert overview.decoded("DTEND").strftime("%Y%m%d") == "20260106"
        assert overview.decoded("DTSTAMP") == datetime(2026, 1, 3, 12, 30, tzinfo=UTC)
        assert overview.decoded("LAST-MODIFIED") == datetime(2026, 1, 3, 12, 30, tzinfo=UTC)

    def test_planner_dst_and_aware_time(self, test_db):
        from unittest.mock import patch

        from backend.database import db_write

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        with db_write() as conn:
            for item_id, item_time, lat, lon in (
                ("paris", "03:30", 48.8, 2.3),
                ("aware", "03:30+02:00", None, None),
            ):
                conn.execute(
                    """INSERT INTO trip_plan_items
                       (id, trip_id, date, time, title, status, lat, lon, created_at, updated_at)
                       VALUES (?, ?, '2026-03-29', ?, ?, 'booked', ?, ?, '2026-01-01', '2026-01-01')""",
                    (item_id, trip_id, item_time, item_id, lat, lon),
                )
        trip = TripRepository().get_by_id(trip_id)
        with patch(
            "backend.airports.timezone.get_timezone_for_coords", return_value="Europe/Paris"
        ):
            with db_conn() as conn:
                text = IcalService().render_calendar(conn, [trip], "Trip", {"plan_items"})
        events = {str(event["SUMMARY"]): event for event in Calendar.from_ical(text).walk("VEVENT")}
        assert events["paris"].decoded("DTSTART") == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
        assert events["aware"].decoded("DTSTART") == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
