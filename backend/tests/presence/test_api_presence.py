"""Black-box tests for /api/trips/{id}/presence and the revision middleware."""

import bcrypt
import pytest
from fastapi.testclient import TestClient

from backend.presence.service import presence_service


@pytest.fixture(autouse=True)
def _fresh():
    presence_service.clear()
    yield
    presence_service.clear()


def _login(api_app, username: str) -> tuple[TestClient, int]:
    from backend.database import db_write

    with db_write() as conn:
        ph = bcrypt.hashpw(b"pass1234", bcrypt.gensalt()).decode()
        conn.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
            (username, ph),
        )
        uid = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()[0]
    c = TestClient(api_app, raise_server_exceptions=True, base_url="https://testserver")
    assert (
        c.post("/api/auth/login", json={"username": username, "password": "pass1234"}).status_code
        == 200
    )
    return c, uid


def _shared_trip(owner: TestClient, owner_id: int, guest_id: int) -> str:
    from backend.database import db_write

    trip_id = owner.post("/api/trips", json={"name": "China"}).json()["id"]
    with db_write() as conn:
        conn.execute(
            "INSERT INTO trip_shares (trip_id, user_id, invited_by, status) VALUES (?, ?, ?, 'accepted')",
            (trip_id, guest_id, owner_id),
        )
    return trip_id


def _beat(c: TestClient, trip_id: str, tab: str = "t1", page: str = "plan", since=None):
    return c.post(f"/api/trips/{trip_id}/presence", json={"tab": tab, "page": page, "since": since})


class TestPresenceApi:
    def test_two_people_on_one_trip_see_each_other(self, api_app):
        thiago, tid = _login(api_app, "pres_thiago")
        barbara, bid = _login(api_app, "pres_barbara")
        trip_id = _shared_trip(thiago, tid, bid)

        assert _beat(thiago, trip_id).json()["viewers"] == []
        r = _beat(barbara, trip_id, page="trip").json()
        assert r["viewers"] == [{"user_id": tid, "username": "pres_thiago", "page": "plan"}]
        assert r["heartbeat_seconds"] > 0
        assert [v["username"] for v in _beat(thiago, trip_id).json()["viewers"]] == ["pres_barbara"]

    def test_leaving_takes_you_off(self, api_app):
        thiago, tid = _login(api_app, "pres_thiago2")
        barbara, bid = _login(api_app, "pres_barbara2")
        trip_id = _shared_trip(thiago, tid, bid)
        _beat(barbara, trip_id, tab="bx")
        assert (
            barbara.delete(f"/api/trips/{trip_id}/presence", params={"tab": "bx"}).status_code
            == 204
        )
        assert _beat(thiago, trip_id).json()["viewers"] == []

    def test_someone_without_access_is_refused(self, api_app):
        thiago, _ = _login(api_app, "pres_owner")
        stranger, _ = _login(api_app, "pres_stranger")
        trip_id = thiago.post("/api/trips", json={"name": "Private"}).json()["id"]
        assert _beat(stranger, trip_id).status_code == 404
        assert _beat(thiago, trip_id).json()["viewers"] == []

    def test_a_bad_page_or_tab_is_refused(self, api_app):
        thiago, _ = _login(api_app, "pres_bad")
        trip_id = thiago.post("/api/trips", json={"name": "X"}).json()["id"]
        assert _beat(thiago, trip_id, page="admin").status_code == 422
        assert _beat(thiago, trip_id, tab="a b").status_code == 422

    def test_unauthenticated(self, client):
        assert (
            client.post("/api/trips/x/presence", json={"tab": "a", "page": "plan"}).status_code
            == 401
        )


class TestRevisionMiddleware:
    def test_a_write_by_someone_else_is_reported_with_their_name(self, api_app):
        thiago, tid = _login(api_app, "rev_thiago")
        barbara, bid = _login(api_app, "rev_barbara")
        trip_id = _shared_trip(thiago, tid, bid)
        before = _beat(thiago, trip_id).json()["revision"]

        r = barbara.post(f"/api/trips/{trip_id}/plan/items", json={"title": "Great Wall"})
        assert r.status_code == 201
        after = _beat(thiago, trip_id, since=before).json()
        assert after["revision"] == before + 1
        assert (after["changed_by_others"], after["changed_by"]) == (True, "rev_barbara")
        # Barbara's own page is not told about her own write.
        mine = _beat(barbara, trip_id, tab="b", since=before).json()
        assert mine["changed_by_others"] is False

    def test_reads_heartbeats_and_refused_writes_do_not(self, api_app):
        thiago, tid = _login(api_app, "rev_thiago2")
        stranger, _ = _login(api_app, "rev_stranger")
        trip_id = thiago.post("/api/trips", json={"name": "X"}).json()["id"]
        start = _beat(thiago, trip_id).json()["revision"]
        thiago.get(f"/api/trips/{trip_id}/plan")
        _beat(thiago, trip_id)
        assert (
            stranger.post(f"/api/trips/{trip_id}/plan/items", json={"title": "x"}).status_code
            == 404
        )
        assert _beat(thiago, trip_id).json()["revision"] == start

    def test_any_feature_under_the_trip_counts(self, api_app):
        thiago, _ = _login(api_app, "rev_any")
        trip_id = thiago.post("/api/trips", json={"name": "X"}).json()["id"]
        start = _beat(thiago, trip_id).json()["revision"]
        assert (
            thiago.patch(
                f"/api/trips/{trip_id}/day-notes/2027-03-24", json={"content": "hi"}
            ).status_code
            < 400
        )
        assert _beat(thiago, trip_id).json()["revision"] == start + 1


class TestFlightEdits:
    def test_editing_a_flight_counts_as_a_change_to_its_trip(self, api_app):
        from backend.database import db_write

        thiago, tid = _login(api_app, "rev_flight")
        trip_id = thiago.post("/api/trips", json={"name": "X"}).json()["id"]
        with db_write() as conn:
            conn.execute(
                "INSERT INTO flights (id, user_id, trip_id, flight_number, departure_airport,"
                " arrival_airport, departure_datetime, arrival_datetime, created_at, updated_at)"
                " VALUES ('f-live', ?, ?, 'TP1', 'LIS', 'OPO', '2027-05-20T10:00:00+00:00',"
                " '2027-05-20T11:00:00+00:00', '2027-01-01', '2027-01-01')",
                (tid, trip_id),
            )
        start = _beat(thiago, trip_id).json()["revision"]
        r = thiago.patch("/api/flights/f-live", json={"notes": "window seat"})
        assert r.status_code < 400, r.text
        assert _beat(thiago, trip_id).json()["revision"] == start + 1
