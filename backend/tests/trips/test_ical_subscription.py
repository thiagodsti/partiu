"""Independent RFC parser checks for subscription calendars."""

from datetime import UTC, date, datetime

from icalendar import Calendar

from backend.database import db_conn
from backend.tests.segments.conftest import seed_trip, seed_user
from backend.tests.trips.test_ical_service import seed_flight
from backend.trips.ical_service import IcalService
from backend.trips.repository import TripRepository


class TestSubscriptionCalendar:
    def test_stay_filters_keep_timed_markers_and_banners_independent(self, test_db):
        from backend.stays.repository import StayRepository
        from backend.tests.stays.conftest import row_values

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        StayRepository().create(
            "synthetic-stay",
            trip_id,
            user,
            row_values(
                name="Sample Property",
                address="1 Example Street",
                lat=None,
                lon=None,
                timezone=None,
                check_in_date="2026-03-28",
                check_out_date="2026-03-30",
                check_in_datetime="2026-03-28T15:00:00+00:00",
                check_out_datetime="2026-03-30T10:00:00+00:00",
            ),
        )
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            timed = IcalService().render_calendar(conn, [trip], "Trip", {"stays"})
            banners = IcalService().render_calendar(conn, [trip], "Trip", {"stay_banners"})
            both = IcalService().render_calendar(
                conn, [trip], "Trip", {"stays", "stay_banners"}
            )

        def event_map(text):
            return {
                str(event["UID"]): event
                for event in Calendar.from_ical(text).walk("VEVENT")
            }

        timed_events = event_map(timed)
        assert set(timed_events) == {
            "synthetic-stay-checkin@partiu",
            "synthetic-stay-checkout@partiu",
        }
        assert timed_events["synthetic-stay-checkin@partiu"].decoded("DTSTART") == datetime(
            2026, 3, 28, 15, 0, tzinfo=UTC
        )
        banner_events = event_map(banners)
        assert set(banner_events) == {"synthetic-stay@partiu"}
        assert banner_events["synthetic-stay@partiu"].decoded("DTSTART") == date(2026, 3, 28)
        assert banner_events["synthetic-stay@partiu"].decoded("DTEND") == date(2026, 3, 31)
        assert set(event_map(both)) == set(timed_events) | set(banner_events)

    def test_stays_without_clocks_get_separate_all_day_markers_and_static_export_is_unchanged(
        self, test_db
    ):
        from backend.stays.repository import StayRepository
        from backend.tests.stays.conftest import row_values

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        StayRepository().create(
            "date-only-stay",
            trip_id,
            user,
            row_values(
                name="Sample Property",
                lat=None,
                lon=None,
                timezone=None,
                check_in_date="2026-06-02",
                check_out_date="2026-06-04",
                check_in_datetime="",
                check_out_datetime="",
            ),
        )
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            text = IcalService().render_calendar(conn, [trip], "Trip", {"stays"})
        events = list(Calendar.from_ical(text).walk("VEVENT"))
        assert {str(event["UID"]) for event in events} == {
            "date-only-stay-checkin@partiu",
            "date-only-stay-checkout@partiu",
        }
        by_uid = {str(event["UID"]): event for event in events}
        assert by_uid["date-only-stay-checkin@partiu"].decoded("DTSTART") == date(2026, 6, 2)
        assert by_uid["date-only-stay-checkout@partiu"].decoded("DTSTART") == date(2026, 6, 4)

        static_text = IcalService()._render_static(
            trip_id, "Trip", [], [], StayRepository().list_for_trip(trip_id), [], []
        )
        static_events = list(Calendar.from_ical(static_text).walk("VEVENT"))
        assert {str(event["UID"]) for event in static_events} == {"date-only-stay@partiu"}

    def test_planner_zone_evidence_is_scoped_inclusive_and_conflicts_float(self, test_db):
        from unittest.mock import patch

        from backend.database import db_write
        from backend.planner.repository import PlannerRepository
        from backend.stays.repository import StayRepository
        from backend.tests.stays.conftest import row_values

        user = seed_user(test_db)
        first_trip = seed_trip(test_db, user)
        other_trip = seed_trip(test_db, user)
        with db_write() as conn:
            conn.execute(
                "UPDATE trips SET created_at='2026-01-01T00:00:00+00:00', updated_at='2026-01-01T00:00:00+00:00' WHERE id IN (?, ?)",
                (first_trip, other_trip),
            )
        planner = PlannerRepository()
        planner.create_stop(
            "boundary-stop",
            first_trip,
            user,
            {
                "name": "Synthetic stop",
                "lat": 1,
                "lon": 1,
                "start_date": "2026-03-29",
                "end_date": "2026-03-30",
            },
        )
        planner.create_stop(
            "other-trip-stop",
            other_trip,
            user,
            {
                "name": "Other synthetic stop",
                "lat": 2,
                "lon": 2,
                "start_date": "2026-03-29",
                "end_date": "2026-03-29",
            },
        )
        StayRepository().create(
            "stay-fallback",
            first_trip,
            user,
            row_values(
                name="Synthetic stay",
                lat=None,
                lon=None,
                timezone="Asia/Tokyo",
                check_in_date="2026-04-01",
                check_out_date="2026-04-02",
                check_in_datetime="",
                check_out_datetime="",
            ),
        )
        with db_write() as conn:
            for item_id, trip_id, day_value, time_value, lat, lon in (
                ("from-stop", first_trip, "2026-03-29", "03:30", None, None),
                ("from-stay-end", first_trip, "2026-04-02", "08:00", None, None),
                ("conflict", first_trip, "2026-03-30", "03:30", None, None),
                ("own-coordinates", first_trip, "2026-03-29", "03:30", 4, 4),
            ):
                conn.execute(
                    """INSERT INTO trip_plan_items
                       (id, trip_id, date, time, title, status, lat, lon, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, 'booked', ?, ?, '2026-01-01', '2026-01-01')""",
                    (item_id, trip_id, day_value, time_value, item_id, lat, lon),
                )
            conn.execute(
                """INSERT INTO trip_plan_stops
                   (id, trip_id, name, lat, lon, start_date, end_date, created_at, updated_at)
                   VALUES ('conflicting-stop', ?, 'Conflict', 5, 5, '2026-03-30', '2026-03-30',
                           '2026-01-01', '2026-01-01')""",
                (first_trip,),
            )
            conn.execute(
                "UPDATE trip_plan_stops SET updated_at='2026-03-01T00:00:00+00:00' WHERE id='boundary-stop'"
            )
        trips = [
            TripRepository().get_by_id(first_trip),
            TripRepository().get_by_id(other_trip),
        ]
        zone_by_coords = {
            (1.0, 1.0): "Europe/Paris",
            (2.0, 2.0): "Pacific/Honolulu",
            (4.0, 4.0): "America/Los_Angeles",
            (5.0, 5.0): "Asia/Tokyo",
        }
        with patch(
            "backend.airports.timezone.get_timezone_for_coords",
            side_effect=lambda lat, lon: zone_by_coords[(lat, lon)],
        ):
            with db_conn() as conn:
                text = IcalService().render_calendar(conn, trips, "Trip", {"booked_items"})
        events = {str(event["SUMMARY"]): event for event in Calendar.from_ical(text).walk("VEVENT")}
        assert events["from-stop"].decoded("DTSTART") == datetime(
            2026, 3, 29, 1, 30, tzinfo=UTC
        )
        assert events["from-stop"].decoded("LAST-MODIFIED") == datetime(
            2026, 3, 1, 0, 0, tzinfo=UTC
        )
        # A stay's checkout date is included, and its filter need not be enabled.
        assert events["from-stay-end"].decoded("DTSTART") == datetime(
            2026, 4, 1, 23, 0, tzinfo=UTC
        )
        # Conflicting applicable evidence leaves the time floating.
        assert events["conflict"].decoded("DTSTART") == datetime(2026, 3, 30, 3, 30)
        assert events["own-coordinates"].decoded("DTSTART") == datetime(
            2026, 3, 29, 10, 30, tzinfo=UTC
        )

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
        private_values = (
            "FLIGHT-PRIVATE",
            "SEGMENT-PRIVATE",
            "STAY-PRIVATE",
            "RENTAL-PRIVATE",
            "PLAN-PRIVATE",
        )
        with db_write() as conn:
            flight_id = conn.execute(
                "SELECT id FROM flights WHERE trip_id = ?", (trip_id,)
            ).fetchone()["id"]
            conn.execute(
                "UPDATE flights SET booking_reference = ?, passenger_name = ? WHERE id = ?",
                (private_values[0], private_values[0], flight_id),
            )
            conn.execute(
                "UPDATE trip_segments SET booking_reference = ?, notes = ? WHERE id = ?",
                (private_values[1], private_values[1], segment_id),
            )
            conn.execute(
                """UPDATE trip_stays SET booking_reference = ?, confirmation = ?, contact = ?,
                   room_type = ?, notes = ? WHERE id = ?""",
                (
                    private_values[2],
                    private_values[2],
                    private_values[2],
                    private_values[2],
                    private_values[2],
                    stay_id,
                ),
            )
            conn.execute(
                "UPDATE trip_car_rentals SET booking_reference = ?, driver_name = ?, notes = ? WHERE id = ?",
                (private_values[3], private_values[3], private_values[3], rental_id),
            )
            conn.execute(
                """INSERT INTO trip_plan_items
                   (id, trip_id, date, title, notes, status, created_at, updated_at)
                   VALUES ('private-plan', ?, '2026-03-29', 'Public title', ?, 'booked',
                           '2026-01-01', '2026-01-01')""",
                (trip_id, private_values[4]),
            )
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            text = IcalService().render_calendar(
                conn,
                [trip],
                "Trip",
                {
                    "flights",
                    "segments",
                    "stays",
                    "stay_banners",
                    "car_rentals",
                    "plan_items",
                    "trip_overview",
                },
            )
        events = {str(event["UID"]): event for event in Calendar.from_ical(text).walk("VEVENT")}
        assert f"{segment_id}@partiu" in events
        assert f"{stay_id}@partiu" in events
        assert f"{stay_id}-checkin@partiu" in events
        assert f"{stay_id}-checkout@partiu" in events
        assert f"{rental_id}-pickup@partiu" in events
        assert f"{rental_id}-dropoff@partiu" in events
        assert f"{trip_id}-span@partiu" in events
        assert "private-plan@partiu" in events
        assert all(secret not in text for secret in private_values)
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

    def test_overview_handles_international_date_line_and_maximum_date(self, test_db):
        from backend.database import db_write

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        seed_flight(
            test_db,
            trip_id,
            user,
            departure_datetime="2026-03-01T10:00:00+00:00",
            arrival_datetime="2026-03-01T14:00:00+00:00",
            departure_timezone="Pacific/Kiritimati",
            arrival_timezone="Pacific/Honolulu",
        )
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            text = IcalService().render_calendar(conn, [trip], "Trip", {"trip_overview"})
        event = list(Calendar.from_ical(text).walk("VEVENT"))[0]
        assert event.decoded("DTSTART").strftime("%Y%m%d") == "20260301"
        assert event.decoded("DTEND").strftime("%Y%m%d") == "20260303"

        with db_write() as conn:
            conn.execute(
                """UPDATE trips SET planned_start_date = '9999-12-30',
                   planned_end_date = '9999-12-31' WHERE id = ?""",
                (trip_id,),
            )
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            text = IcalService().render_calendar(conn, [trip], "Trip", {"trip_overview"})
        assert not list(Calendar.from_ical(text).walk("VEVENT"))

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

    def test_planner_filter_sets_are_independent_and_legacy_is_booked_or_done(self, test_db):
        from backend.database import db_write

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        with db_write() as conn:
            for item_id, status in (
                ("booked-only", "booked"),
                ("done-only", "done"),
                ("idea-only", "idea"),
            ):
                conn.execute(
                    """INSERT INTO trip_plan_items
                       (id, trip_id, date, title, status, created_at, updated_at)
                       VALUES (?, ?, '2026-03-29', ?, ?, '2026-01-01', '2026-01-01')""",
                    (item_id, trip_id, item_id, status),
                )
        trip = TripRepository().get_by_id(trip_id)
        with db_conn() as conn:
            booked = IcalService().render_calendar(conn, [trip], "Trip", ("booked_items",))
            completed = IcalService().render_calendar(conn, [trip], "Trip", ("completed_items",))
            both = IcalService().render_calendar(conn, [trip], "Trip", ("plan_items",))

        def summaries(text):
            return {str(event["SUMMARY"]) for event in Calendar.from_ical(text).walk("VEVENT")}

        assert summaries(booked) == {"booked-only"}
        assert summaries(completed) == {"done-only"}
        assert summaries(both) == {"booked-only", "done-only"}

    def test_overview_revision_advances_when_planner_item_is_cleared_or_deleted(self, test_db):
        from unittest.mock import patch

        from backend.database import db_write
        from backend.planner.repository import PlannerRepository

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        with db_write() as conn:
            conn.execute(
                """UPDATE trips SET planned_start_date = '2026-03-01',
                   planned_end_date = '2026-03-03', updated_at = '2026-01-01T00:00:00+00:00'
                   WHERE id = ?""",
                (trip_id,),
            )
        repo = PlannerRepository()
        with patch("backend.planner.repository.now_iso", return_value="2026-01-02T00:00:00+00:00"):
            repo.create_item(
                "overview-delete",
                trip_id,
                user,
                {"date": "2026-03-06", "title": "Booked", "status": "booked"},
            )

        def revision():
            current_trip = TripRepository().get_by_id(trip_id)
            with db_conn() as conn:
                text = IcalService().render_calendar(
                    conn, [current_trip], "Trip", {"trip_overview"}
                )
            event = list(Calendar.from_ical(text).walk("VEVENT"))[0]
            return event.decoded("LAST-MODIFIED"), event.decoded("DTEND")

        before, before_end = revision()
        assert before_end == date(2026, 3, 7)
        with patch("backend.planner.repository.now_iso", return_value="2026-01-03T00:00:00+00:00"):
            repo.update_item("overview-delete", trip_id, {"date": None, "status": "idea"})
        cleared, cleared_end = revision()
        assert cleared > before
        assert cleared_end == date(2026, 3, 4)
        with patch("backend.planner.repository.now_iso", return_value="2026-01-04T00:00:00+00:00"):
            repo.update_item("overview-delete", trip_id, {"date": "2026-03-06", "status": "done"})
        completed, completed_end = revision()
        assert completed > cleared
        assert completed_end == date(2026, 3, 7)
        with patch("backend.planner.repository.now_iso", return_value="2026-01-05T00:00:00+00:00"):
            repo.delete_item("overview-delete", trip_id)
        deleted, deleted_end = revision()
        assert deleted > completed
        assert deleted_end == date(2026, 3, 4)

    def test_flight_status_transition_advances_overview_revision(self, test_db):
        from unittest.mock import patch

        from backend.database import db_write
        from backend.flights.repository import FlightRepository

        user = seed_user(test_db)
        trip_id = seed_trip(test_db, user)
        seed_flight(
            test_db,
            trip_id,
            user,
            departure_datetime="2026-03-06T10:00:00+00:00",
            arrival_datetime="2026-03-06T12:00:00+00:00",
            status="confirmed",
        )
        with db_write() as conn:
            row = conn.execute("SELECT id FROM flights WHERE trip_id = ?", (trip_id,)).fetchone()
            conn.execute(
                """UPDATE trips SET updated_at = '2026-01-01T00:00:00+00:00',
                   planned_start_date = '2026-03-01', planned_end_date = '2026-03-03'
                   WHERE id = ?""",
                (trip_id,),
            )

        def revision():
            current_trip = TripRepository().get_by_id(trip_id)
            with db_conn() as conn:
                text = IcalService().render_calendar(
                    conn, [current_trip], "Trip", {"trip_overview"}
                )
            event = list(Calendar.from_ical(text).walk("VEVENT"))[0]
            return event.decoded("LAST-MODIFIED"), event.decoded("DTEND")

        before, before_end = revision()
        assert before_end == date(2026, 3, 7)
        with patch("backend.flights.repository.now_iso", return_value="2026-01-03T00:00:00+00:00"):
            FlightRepository().update(row["id"], user, {"status": "cancelled"})
        after, after_end = revision()
        assert after > before
        assert after_end == date(2026, 3, 4)
