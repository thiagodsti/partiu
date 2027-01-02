from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.calendar_subscriptions import routes
from backend.middleware import FirstRunMiddleware


class TestCalendarSubscriptions:
    def test_management_and_feed_headers(self, test_db):
        app = FastAPI()
        app.add_middleware(FirstRunMiddleware)  # type: ignore[arg-type]
        app.include_router(routes.router)
        from backend.auth import routes as auth_routes

        app.include_router(auth_routes.router)
        with TestClient(app, base_url="https://testserver") as client:
            assert (
                client.post(
                    "/api/auth/setup", json={"username": "admin", "password": "password123"}
                ).status_code
                == 200
            )
            created = client.post(
                "/api/calendar-subscriptions", json={"name": "Travel", "scope": "all"}
            )
            assert created.status_code == 201
            assert created.headers["cache-control"] == "no-store"
            item = created.json()
            assert item["event_filters"] == [
                "flights",
                "stays",
                "segments",
                "car_rentals",
                "booked_items",
                "completed_items",
                "trip_overview",
            ]
            compatibility = client.post(
                "/api/calendar-subscriptions",
                json={"name": "Older client", "scope": "all", "event_filters": ["plan_items"]},
            )
            assert compatibility.status_code == 201
            assert compatibility.json()["event_filters"] == ["booked_items", "completed_items"]
            from backend.database import db_conn

            token = item["feed_path"].split("/")[3]
            with db_conn() as conn:
                stored = conn.execute(
                    "SELECT token_hash FROM calendar_subscriptions WHERE id=?", (item["id"],)
                ).fetchone()[0]
            assert token != stored
            assert token not in str(client.get("/api/calendar-subscriptions").json())
            edited = client.patch(
                f"/api/calendar-subscriptions/{item['id']}", json={"name": "New name"}
            )
            assert edited.status_code == 200 and token not in edited.text
            assert (
                client.patch(
                    f"/api/calendar-subscriptions/{item['id']}", json={"event_filters": None}
                ).status_code
                == 422
            )
            with TestClient(app, base_url="https://testserver") as anonymous:
                assert anonymous.get("/api/calendar-subscriptions").status_code == 401
                assert anonymous.get(item["feed_path"]).status_code == 200
            feed = client.get(item["feed_path"])
            assert feed.status_code == 200
            assert feed.headers["referrer-policy"] == "no-referrer"
            assert (
                client.get(
                    item["feed_path"], headers={"If-None-Match": "W/" + feed.headers["etag"]}
                ).status_code
                == 304
            )
            assert (
                client.get(item["feed_path"], headers={"If-None-Match": '"a,*,b"'}).status_code
                == 200
            )
            head = client.head(item["feed_path"])
            assert (
                head.status_code == 200
                and head.content == b""
                and head.headers["etag"] == feed.headers["etag"]
            )
            assert int(head.headers["content-length"]) == len(feed.content)
            assert (
                client.post(
                    "/api/calendar-subscriptions",
                    json={"name": "bad", "scope": "all", "trip_id": ""},
                ).status_code
                == 422
            )
            rotated = client.post(f"/api/calendar-subscriptions/{item['id']}/regenerate")
            assert rotated.status_code == 200
            assert rotated.headers["cache-control"] == "no-store"
            revoked = client.get(item["feed_path"], headers={"If-None-Match": feed.headers["etag"]})
            assert revoked.status_code == 404
            assert revoked.headers["cache-control"] == "no-store"
            assert revoked.headers["referrer-policy"] == "no-referrer"
            assert client.get(rotated.json()["feed_path"]).status_code == 200
            assert client.delete(f"/api/calendar-subscriptions/{item['id']}").status_code == 204
            assert client.get(rotated.json()["feed_path"]).status_code == 404

    def test_api_key_cannot_manage(self, auth_client, client):
        key = auth_client.post("/api/api-keys", json={"name": "script", "scope": "write"}).json()[
            "key"
        ]
        response = client.get(
            "/api/calendar-subscriptions", headers={"Authorization": f"Bearer {key}"}
        )
        assert response.status_code == 403
        assert client.get(f"/api/calendar-feeds/{key}/travel.ics").status_code == 404
        created = auth_client.post(
            "/api/calendar-subscriptions", json={"name": "Feed token", "scope": "all"}
        ).json()
        feed_token = created["feed_path"].split("/")[3]
        response = client.get("/api/trips", headers={"Authorization": f"Bearer {feed_token}"})
        assert response.status_code == 401

    def test_real_feed_excludes_inaccessible_flights(self, auth_client, test_db):
        from backend.database import db_write
        from backend.tests.segments.conftest import seed_trip, seed_user
        from backend.tests.trips.test_ical_service import events, seed_flight, value_of

        other = seed_user(test_db)
        trips = {
            name: seed_trip(test_db, owner)
            for name, owner in (
                ("own", 1),
                ("shared", other),
                ("pending", other),
                ("unrelated", other),
            )
        }
        numbers = {"own": "LH101", "shared": "LH102", "pending": "LH103", "unrelated": "LH104"}
        for name, trip in trips.items():
            seed_flight(test_db, trip, 1 if name == "own" else other, flight_number=numbers[name])
        with db_write() as conn:
            for name, status in (("shared", "accepted"), ("pending", "pending")):
                conn.execute(
                    "INSERT INTO trip_shares (trip_id, user_id, invited_by, status) VALUES (?, 1, ?, ?)",
                    (trips[name], other, status),
                )
        created = auth_client.post(
            "/api/calendar-subscriptions",
            json={"name": "All", "scope": "all", "event_filters": ["flights"]},
        ).json()
        path = created["feed_path"]

        def summaries():
            response = auth_client.get(path)
            assert response.status_code == 200
            blocks = events(response.text)
            assert all(value_of(block, "UID") for block in blocks)
            return [value_of(block, "SUMMARY") for block in blocks]

        before = summaries()
        assert len(before) == 2
        assert any("LH101" in summary for summary in before)
        assert any("LH102" in summary for summary in before)
        with db_write() as conn:
            conn.execute("DELETE FROM trip_shares WHERE trip_id=?", (trips["shared"],))
        after = summaries()
        assert len(after) == 1 and "LH101" in after[0]
        with db_write() as conn:
            conn.execute(
                "INSERT INTO trip_shares (trip_id, user_id, invited_by, status) VALUES (?, 1, ?, 'accepted')",
                (trips["shared"], other),
            )
        restored = summaries()
        assert len(restored) == 2
        assert any("LH101" in summary for summary in restored)
        assert any("LH102" in summary for summary in restored)
        with db_write() as conn:
            conn.execute("DELETE FROM trips WHERE id=?", (trips["own"],))
        remaining = summaries()
        assert len(remaining) == 1 and "LH102" in remaining[0]
