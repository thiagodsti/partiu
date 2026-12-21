from unittest.mock import patch

from backend.calendar_subscriptions.service import CalendarSubscriptionService
from backend.database import db_write


class TestScope:
    def test_scopes_and_revoked_share(self, test_db):
        with db_write() as conn:
            for uid in (1, 2):
                conn.execute(
                    "INSERT INTO users (id, username, password_hash, created_at) VALUES (?, ?, 'x', '2026-01-01')",
                    (uid, f"user{uid}"),
                )
            for trip, owner in (("own", 1), ("shared", 2), ("pending", 2)):
                conn.execute(
                    "INSERT INTO trips (id, name, user_id, created_at, updated_at) VALUES (?, ?, ?, '2026-01-01', '2026-01-01')",
                    (trip, trip, owner),
                )
            for trip, status in (("shared", "accepted"), ("pending", "pending")):
                conn.execute(
                    "INSERT INTO trip_shares (trip_id, user_id, invited_by, status) VALUES (?, 1, 2, ?)",
                    (trip, status),
                )
        service = CalendarSubscriptionService()
        tokens = {
            scope: service.create(1, scope, scope, "shared" if scope == "trip" else None, None)[1]
            for scope in ("all", "owned", "shared", "trip")
        }
        with patch(
            "backend.calendar_subscriptions.service.IcalService.render_calendar",
            return_value="calendar",
        ) as render:
            for scope, expected in (
                ("all", {"own", "shared"}),
                ("owned", {"own"}),
                ("shared", {"shared"}),
                ("trip", {"shared"}),
            ):
                assert service.render(tokens[scope]) == "calendar"
                assert {trip.id for trip in render.call_args.args[1]} == expected
            with db_write() as conn:
                conn.execute("DELETE FROM trip_shares WHERE trip_id='shared'")
            assert service.render(tokens["trip"]) == "calendar"
            assert render.call_args.args[1] == []
            subscription = service.list_for_user(1)[-1]
            assert service.list_for_user(2) == []
            assert service.update(2, subscription.id, {"name": "intruder"}) is None
            assert service.rotate(2, subscription.id) is None
            assert not service.delete(2, subscription.id)
            assert service.update(1, subscription.id, {"name": "renamed"}) is not None
