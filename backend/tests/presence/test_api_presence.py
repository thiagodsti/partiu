"""Black-box tests for /api/trips/{id}/live and the revision middleware."""

import json

import bcrypt
import pytest
from fastapi.testclient import TestClient

from backend.presence.service import presence_service


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    from backend.presence import routes

    # A closed test stream is noticed at the next keepalive; do not wait 20 s.
    # The test client reads a stream only once it ends: end them quickly.
    monkeypatch.setattr(routes, "KEEPALIVE_SECONDS", 0.05)
    monkeypatch.setattr(routes, "MAX_STREAM_SECONDS", 0.2)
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
    r = c.post("/api/auth/login", json={"username": username, "password": "pass1234"})
    assert r.status_code == 200
    return c, uid


def _share(trip_id: str, owner_id: int, guest_id: int) -> None:
    from backend.database import db_write

    with db_write() as conn:
        conn.execute(
            "INSERT INTO trip_shares (trip_id, user_id, invited_by, status)"
            " VALUES (?, ?, ?, 'accepted')",
            (trip_id, guest_id, owner_id),
        )


def _first_event(c: TestClient, trip_id: str, page: str = "plan", last_id: str | None = None):
    headers = {"Last-Event-ID": last_id} if last_id else {}
    with c.stream("GET", f"/api/trips/{trip_id}/live?page={page}", headers=headers) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        event_id = None
        for line in r.iter_lines():
            if line.startswith("id: "):
                event_id = line[4:]
            if line.startswith("data: "):
                return json.loads(line[6:]), event_id
    raise AssertionError("no event")


class TestLiveStream:
    def test_the_stream_opens_with_who_is_there_and_the_revision(self, api_app):
        thiago, tid = _login(api_app, "live_thiago")
        barbara, bid = _login(api_app, "live_barbara")
        trip_id = thiago.post("/api/trips", json={"name": "China"}).json()["id"]
        _share(trip_id, tid, bid)
        # Barbara is on the trip page (a subscriber the service holds).
        import asyncio

        async def open_and_check():
            presence_service.subscribe(trip_id, bid, "live_barbara", "trip")

        loop = asyncio.new_event_loop()
        loop.run_until_complete(open_and_check())
        hello, event_id = _first_event(thiago, trip_id)
        loop.close()
        assert hello["type"] == "hello"
        assert hello["viewers"] == [
            {
                "user_id": bid,
                "username": "live_barbara",
                "display_name": None,
                "avatar_version": None,
                "page": "trip",
            }
        ]
        assert event_id == f"{presence_service.generation}:{hello['revision']}"
        assert hello["changed"] is False

    def test_reconnecting_after_someone_else_wrote_says_so(self, api_app):
        thiago, tid = _login(api_app, "live_t2")
        barbara, bid = _login(api_app, "live_b2")
        trip_id = thiago.post("/api/trips", json={"name": "China"}).json()["id"]
        _share(trip_id, tid, bid)
        _, seen = _first_event(thiago, trip_id)
        assert (
            barbara.post(f"/api/trips/{trip_id}/plan/items", json={"title": "Wall"}).status_code
            == 201
        )
        hello, _ = _first_event(thiago, trip_id, last_id=seen)
        assert (hello["changed"], hello["changed_by"]) == (True, "live_b2")
        # Barbara's own reconnect is not told about her own write.
        mine, _ = _first_event(barbara, trip_id, last_id=seen)
        assert mine["changed"] is False

    def test_someone_not_on_the_trip_is_refused(self, api_app):
        thiago, _ = _login(api_app, "live_owner")
        stranger, _ = _login(api_app, "live_stranger")
        trip_id = thiago.post("/api/trips", json={"name": "Private"}).json()["id"]
        assert stranger.get(f"/api/trips/{trip_id}/live?page=plan").status_code == 404
        assert presence_service.others(trip_id, 0) == []

    def test_a_bad_page_is_refused(self, api_app):
        thiago, _ = _login(api_app, "live_bad")
        trip_id = thiago.post("/api/trips", json={"name": "X"}).json()["id"]
        assert thiago.get(f"/api/trips/{trip_id}/live?page=admin").status_code == 422

    def test_unauthenticated(self, client):
        assert client.get("/api/trips/x/live?page=plan").status_code == 401


class TestRevisionMiddleware:
    def test_writes_count_reads_and_refused_writes_do_not(self, api_app):
        thiago, _ = _login(api_app, "rev_thiago")
        stranger, _ = _login(api_app, "rev_stranger")
        trip_id = thiago.post("/api/trips", json={"name": "X"}).json()["id"]
        start = presence_service.revision(trip_id)
        thiago.get(f"/api/trips/{trip_id}/plan")
        assert (
            stranger.post(f"/api/trips/{trip_id}/plan/items", json={"title": "x"}).status_code
            == 404
        )
        assert presence_service.revision(trip_id) == start
        thiago.post(f"/api/trips/{trip_id}/plan/items", json={"title": "x"})
        thiago.patch(f"/api/trips/{trip_id}/day-notes/2027-03-24", json={"content": "hi"})
        assert presence_service.revision(trip_id) == start + 2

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
        start = presence_service.revision(trip_id)
        assert thiago.patch("/api/flights/f-live", json={"notes": "window"}).status_code < 400
        assert presence_service.revision(trip_id) == start + 1


class TestRevokedWhileOpen:
    def test_taken_off_the_trip_the_stream_says_gone_and_stops(self, api_app):
        import threading
        import time

        from backend.database import db_write

        thiago, tid = _login(api_app, "gone_owner")
        barbara, bid = _login(api_app, "gone_partner")
        trip_id = thiago.post("/api/trips", json={"name": "China"}).json()["id"]
        _share(trip_id, tid, bid)

        def revoke():
            # Only once the stream is open, so this is revocation mid-stream.
            for _ in range(200):
                if presence_service.others(trip_id, tid):
                    break
                time.sleep(0.005)
            with db_write() as conn:
                conn.execute(
                    "DELETE FROM trip_shares WHERE trip_id = ? AND user_id = ?", (trip_id, bid)
                )

        worker = threading.Thread(target=revoke)
        worker.start()
        with barbara.stream("GET", f"/api/trips/{trip_id}/live?page=plan") as r:
            body = "".join(r.iter_text())
        worker.join()
        assert "event: gone" in body
        assert presence_service.others(trip_id, tid) == []


class TestEventIds:
    def test_only_cursor_moving_events_carry_an_id(self):
        from backend.presence.routes import _frame

        assert _frame({"type": "presence", "viewers": []}, None).startswith("data: ")
        assert _frame({"type": "change", "revision": 3}, 3).startswith(
            f"id: {presence_service.generation}:3\n"
        )
