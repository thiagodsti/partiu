"""Tests for /api/trips routes."""

from unittest.mock import AsyncMock, patch

import pytest


def _make_flight(
    client,
    dep="GRU",
    arr="LHR",
    dep_dt="2025-06-01T10:00:00",
    arr_dt="2025-06-01T22:00:00",
    flight_num="LA8094",
    trip_id=None,
):
    payload = {
        "flight_number": flight_num,
        "departure_airport": dep,
        "departure_datetime": dep_dt,
        "arrival_airport": arr,
        "arrival_datetime": arr_dt,
    }
    if trip_id:
        payload["trip_id"] = trip_id
    with patch("backend.integrations.aircraft.sync.fetch_aircraft_for_new_flights"):
        r = client.post("/api/flights", json=payload)
    assert r.status_code == 201
    return r.json()["id"]


# ---------------------------------------------------------------------------
# List & Get
# ---------------------------------------------------------------------------


class TestTripsListGet:
    def test_list_trips_empty(self, auth_client):
        r = auth_client.get("/api/trips")
        assert r.status_code == 200
        assert r.json()["trips"] == []

    def test_list_trips_returns_created(self, auth_client):
        auth_client.post("/api/trips", json={"name": "My Trip"})
        r = auth_client.get("/api/trips")
        trips = r.json()["trips"]
        assert len(trips) == 1
        assert trips[0]["name"] == "My Trip"

    def test_list_trips_has_flight_count(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        _make_flight(auth_client, trip_id=trip_id)
        r2 = auth_client.get("/api/trips")
        trip = r2.json()["trips"][0]
        assert trip["flight_count"] == 1

    def test_list_trips_counts_ground_legs_and_stays(self, auth_client):
        """A trip of two trains used to read "0 flights" on its card, which is
        true and useless — the card now names what the trip is made of."""
        trip_id = auth_client.post("/api/trips", json={"name": "Rail trip"}).json()["id"]
        for number, dep, arr in (
            ("605", "2026-11-02T09:00", "2026-11-02T13:30"),
            ("606", "2026-11-05T09:00", "2026-11-05T13:30"),
        ):
            auth_client.post(
                f"/api/trips/{trip_id}/segments",
                json={
                    "type": "train",
                    "number": number,
                    "departure": {"name": "Stockholm C", "lat": 59.33, "lon": 18.06},
                    "arrival": {"name": "Oslo S", "lat": 59.91, "lon": 10.75},
                    "departure_datetime": dep,
                    "arrival_datetime": arr,
                },
            )
        auth_client.post(
            f"/api/trips/{trip_id}/stays",
            json={
                "kind": "hotel",
                "place": {"name": "Grand Hotel"},
                "check_in_datetime": "2026-11-02T15:00",
                "check_out_datetime": "2026-11-05T11:00",
            },
        )

        trip = auth_client.get("/api/trips").json()["trips"][0]
        assert trip["flight_count"] == 0
        assert trip["segment_count"] == 2
        assert trip["stay_count"] == 1
        # One kind of ground transport, so the card can say "trains".
        assert trip["segment_types"] == ["train"]

    def test_segment_types_lists_every_kind_used(self, auth_client):
        trip_id = auth_client.post("/api/trips", json={"name": "Mixed"}).json()["id"]
        for kind in ("train", "ferry"):
            auth_client.post(
                f"/api/trips/{trip_id}/segments",
                json={
                    "type": kind,
                    "departure": {"name": "A"},
                    "arrival": {"name": "B"},
                    "departure_datetime": "2026-11-02T09:00",
                    "arrival_datetime": "2026-11-02T13:30",
                },
            )

        trip = auth_client.get("/api/trips").json()["trips"][0]
        assert trip["segment_types"] == ["ferry", "train"]

    def test_an_empty_trip_still_reports_zero_counts(self, auth_client):
        auth_client.post("/api/trips", json={"name": "Empty"})
        trip = auth_client.get("/api/trips").json()["trips"][0]
        assert (trip["flight_count"], trip["segment_count"], trip["stay_count"]) == (0, 0, 0)
        assert trip["segment_types"] == []

    def test_list_trips_unauthenticated(self, client):
        client.post("/api/auth/setup", json={"username": "admin", "password": "password123"})
        client.cookies.clear()
        r = client.get("/api/trips")
        assert r.status_code == 401

    def test_get_trip_returns_flights(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        _make_flight(auth_client, trip_id=trip_id)
        r2 = auth_client.get(f"/api/trips/{trip_id}")
        assert r2.status_code == 200
        data = r2.json()
        assert data["name"] == "My Trip"
        assert len(data["flights"]) == 1
        # The mail each flight came from stays on /api/flights/{id}/email.
        assert "email_body" not in data["flights"][0]

    def test_get_trip_not_found(self, auth_client):
        r = auth_client.get("/api/trips/nonexistent-id")
        assert r.status_code == 404

    def test_get_trip_booking_refs_parsed(self, auth_client):
        auth_client.post("/api/trips", json={"name": "My Trip", "booking_refs": ["ABC123"]})
        r = auth_client.get("/api/trips")
        trip = r.json()["trips"][0]
        assert trip["booking_refs"] == ["ABC123"]


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


class TestTripCreate:
    def test_create_trip_minimal(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Beach Holiday"})
        assert r.status_code == 201
        data = r.json()
        assert data["name"] == "Beach Holiday"
        assert "id" in data

    def test_create_trip_full(self, auth_client):
        r = auth_client.post(
            "/api/trips",
            json={
                "name": "My Trip",
                "booking_refs": ["ABC123", "DEF456"],
                "start_date": "2025-06-01",
                "end_date": "2025-06-15",
                "origin_airport": "GRU",
                "destination_airport": "LHR",
            },
        )
        assert r.status_code == 201

    def test_create_trip_unauthenticated(self, client):
        client.post("/api/auth/setup", json={"username": "admin", "password": "password123"})
        client.cookies.clear()
        r = client.post("/api/trips", json={"name": "My Trip"})
        assert r.status_code == 401


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------


class TestTripUpdate:
    def test_update_trip_name(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Old Name"})
        trip_id = r.json()["id"]
        r2 = auth_client.patch(f"/api/trips/{trip_id}", json={"name": "New Name"})
        assert r2.status_code == 200
        r3 = auth_client.get(f"/api/trips/{trip_id}")
        assert r3.json()["name"] == "New Name"

    def test_update_trip_booking_refs(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        auth_client.patch(f"/api/trips/{trip_id}", json={"booking_refs": ["NEW123"]})
        r2 = auth_client.get(f"/api/trips/{trip_id}")
        assert r2.json()["booking_refs"] == ["NEW123"]

    def test_update_trip_dates(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        auth_client.patch(
            f"/api/trips/{trip_id}",
            json={
                "start_date": "2025-07-01",
                "end_date": "2025-07-10",
                "origin_airport": "GRU",
                "destination_airport": "CDG",
            },
        )
        r2 = auth_client.get(f"/api/trips/{trip_id}")
        assert r2.json()["start_date"] == "2025-07-01"

    def test_update_trip_no_changes(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        r2 = auth_client.patch(f"/api/trips/{trip_id}", json={})
        assert r2.status_code == 200

    def test_update_trip_not_found(self, auth_client):
        r = auth_client.patch("/api/trips/nonexistent", json={"name": "x"})
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------


class TestTripDelete:
    def test_delete_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        r2 = auth_client.delete(f"/api/trips/{trip_id}")
        assert r2.status_code == 204
        r3 = auth_client.get(f"/api/trips/{trip_id}")
        assert r3.status_code == 404

    def test_delete_trip_cascades_flights(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        fid = _make_flight(auth_client, trip_id=trip_id)
        auth_client.delete(f"/api/trips/{trip_id}")
        # Flight should be deleted along with the trip
        r2 = auth_client.get(f"/api/flights/{fid}")
        assert r2.status_code == 404


# ---------------------------------------------------------------------------
# Flight assignment
# ---------------------------------------------------------------------------


class TestFlightAssignment:
    def test_add_flight_to_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        fid = _make_flight(auth_client)
        r2 = auth_client.post(f"/api/trips/{trip_id}/flights/{fid}")
        assert r2.status_code == 200
        assert r2.json()["ok"] is True

    def test_add_flight_trip_not_found(self, auth_client):
        fid = _make_flight(auth_client)
        r = auth_client.post(f"/api/trips/bad-trip-id/flights/{fid}")
        assert r.status_code == 404

    def test_add_flight_flight_not_found(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        r2 = auth_client.post(f"/api/trips/{trip_id}/flights/bad-flight-id")
        assert r2.status_code == 404

    def test_remove_flight_from_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        fid = _make_flight(auth_client, trip_id=trip_id)
        r2 = auth_client.delete(f"/api/trips/{trip_id}/flights/{fid}")
        assert r2.status_code == 200
        r3 = auth_client.get(f"/api/flights/{fid}")
        assert r3.json()["trip_id"] is None


# ---------------------------------------------------------------------------
# Image endpoints
# ---------------------------------------------------------------------------


class TestTripImage:
    def test_get_image_trip_not_found(self, auth_client):
        r = auth_client.get("/api/trips/nonexistent/image")
        assert r.status_code == 404

    def test_get_image_no_city_returns_404(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        with patch(
            "backend.trips.image_service.fetch_trip_image", new=AsyncMock(return_value=False)
        ):
            r2 = auth_client.get(f"/api/trips/{trip_id}/image")
        assert r2.status_code == 404

    def test_get_image_already_failed_returns_404(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        # Mark image as previously fetched (failed)
        from backend.database import db_write

        with db_write() as conn:
            conn.execute(
                "UPDATE trips SET image_fetched_at = '2025-01-01T00:00:00' WHERE id = ?", (trip_id,)
            )
        r2 = auth_client.get(f"/api/trips/{trip_id}/image")
        assert r2.status_code == 404

    def test_refresh_image_trip_not_found(self, auth_client):
        r = auth_client.post("/api/trips/nonexistent/image/refresh")
        assert r.status_code == 404

    def test_refresh_image_no_city_returns_404(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "No City"})
        trip_id = r.json()["id"]
        with patch(
            "backend.trips.image_service.fetch_trip_image", new=AsyncMock(return_value=False)
        ):
            r2 = auth_client.post(f"/api/trips/{trip_id}/image/refresh")
        assert r2.status_code == 404

    def test_get_image_with_destination_airport_fetches(self, auth_client, tmp_path):
        r = auth_client.post(
            "/api/trips",
            json={
                "name": "London Trip",
                "destination_airport": "LHR",
            },
        )
        trip_id = r.json()["id"]
        # Insert a fake airport
        from backend.database import db_write

        with db_write() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO airports (iata_code, name, city_name, country_code, latitude, longitude) "
                "VALUES ('LHR', 'Heathrow', 'London', 'GB', 51.47, -0.46)"
            )
        # Mock fetch to succeed and create a fake file
        fake_image = tmp_path / "fake.jpg"
        fake_image.write_bytes(b"\xff\xd8\xff")

        async def _mock_fetch(trip_id, city_name, force_refresh=False):
            import shutil

            from backend.integrations.wikipedia.client import trip_image_path

            shutil.copy(str(fake_image), str(trip_image_path(trip_id)))
            return True

        with patch("backend.trips.image_service.fetch_trip_image", side_effect=_mock_fetch):
            r2 = auth_client.get(f"/api/trips/{trip_id}/image")
        assert r2.status_code == 200


class TestTripIcal:
    def test_ical_not_found(self, auth_client):
        r = auth_client.get("/api/trips/nonexistent/ical")
        assert r.status_code == 404

    def test_ical_empty_trip(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Empty Trip"})
        trip_id = r.json()["id"]
        r = auth_client.get(f"/api/trips/{trip_id}/ical")
        assert r.status_code == 200
        assert "text/calendar" in r.headers["content-type"]
        body = r.text
        assert "BEGIN:VCALENDAR" in body
        assert "END:VCALENDAR" in body
        assert "BEGIN:VEVENT" not in body

    def test_ical_with_flights(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "GRU to LHR"})
        trip_id = r.json()["id"]
        _make_flight(auth_client, trip_id=trip_id)
        r = auth_client.get(f"/api/trips/{trip_id}/ical")
        assert r.status_code == 200
        body = r.text
        assert "BEGIN:VEVENT" in body
        assert "END:VEVENT" in body
        assert "LA8094" in body
        assert "GRU" in body
        assert "LHR" in body
        assert "BEGIN:VALARM" in body
        assert "TRIGGER:-PT1H" in body

    def test_ical_includes_booking_ref_and_seat(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "Trip"})
        trip_id = r.json()["id"]
        with patch("backend.integrations.aircraft.sync.fetch_aircraft_for_new_flights"):
            auth_client.post(
                "/api/flights",
                json={
                    "flight_number": "AD4444",
                    "departure_airport": "CGH",
                    "departure_datetime": "2025-08-01T06:00:00",
                    "arrival_airport": "GIG",
                    "arrival_datetime": "2025-08-01T07:10:00",
                    "booking_reference": "XYZ123",
                    "seat": "12A",
                    "trip_id": trip_id,
                },
            )
        r = auth_client.get(f"/api/trips/{trip_id}/ical")
        body = r.text
        assert "XYZ123" in body
        assert "12A" in body

    def test_ical_content_disposition_header(self, auth_client):
        r = auth_client.post("/api/trips", json={"name": "My Trip"})
        trip_id = r.json()["id"]
        r = auth_client.get(f"/api/trips/{trip_id}/ical")
        assert "attachment" in r.headers["content-disposition"]
        assert ".ics" in r.headers["content-disposition"]

    def test_ical_other_user_cannot_access(self, auth_client, test_db):
        import bcrypt

        from backend.database import db_write

        with db_write() as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                (
                    "other",
                    bcrypt.hashpw(b"pass", bcrypt.gensalt()).decode(),
                ),
            )
        from fastapi.testclient import TestClient

        from backend.main import app

        other = TestClient(app)
        other.post("/api/auth/login", json={"username": "other", "password": "pass"})

        r = auth_client.post("/api/trips", json={"name": "Private Trip"})
        trip_id = r.json()["id"]
        r2 = other.get(f"/api/trips/{trip_id}/ical")
        assert r2.status_code in (401, 404)
