from unittest.mock import patch

import pytest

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
            with pytest.raises(LookupError):
                service.update(1, subscription.id, {"trip_id": "pending"})
            with db_write() as conn:
                conn.execute(
                    "INSERT INTO trip_shares (trip_id, user_id, invited_by, status) VALUES ('shared', 1, 2, 'accepted')"
                )
            assert service.render(tokens["trip"]) == "calendar"
            assert [trip.id for trip in render.call_args.args[1]] == ["shared"]
            assert service.list_for_user(2) == []
            assert service.update(2, subscription.id, {"name": "intruder"}) is None
            assert service.rotate(2, subscription.id) is None
            assert not service.delete(2, subscription.id)
            assert service.update(1, subscription.id, {"name": "renamed"}) is not None

    def test_filter_compatibility_and_canonical_order(self, test_db):
        with db_write() as conn:
            conn.execute(
                "INSERT INTO users (id, username, password_hash, created_at) VALUES (1, 'user', 'x', '2026-01-01')"
            )
        service = CalendarSubscriptionService()
        assert service._filters(["plan_items", "flights"]) == (
            "flights",
            "booked_items",
            "completed_items",
        )
        assert service._filters(["completed_items", "flights", "booked_items"]) == (
            "flights",
            "booked_items",
            "completed_items",
        )
        item, _ = service.create(1, "Legacy", "all", None, None)
        assert item.event_filters == (
            "flights",
            "stays",
            "segments",
            "car_rentals",
            "booked_items",
            "completed_items",
            "trip_overview",
        )
        # Explicit selections remain explicit when a subscription is edited.
        edited = service.update(1, item.id, {"name": "Renamed"})
        assert edited is not None and edited.event_filters == item.event_filters
        explicit, _ = service.create(1, "Explicit", "all", None, ["stays"])
        assert explicit.event_filters == ("stays",)
        with db_write() as conn:
            conn.execute(
                'UPDATE calendar_subscriptions SET event_filters=\'["trip_overview","plan_items","flights"]\' WHERE id=?',
                (item.id,),
            )
        assert service.list_for_user(1)[0].event_filters == (
            "flights",
            "booked_items",
            "completed_items",
            "trip_overview",
        )
        for filters in (["flights", "flights"], ["plan_items", "booked_items"], ["unknown"]):
            with pytest.raises(ValueError):
                service._filters(filters)

    def test_subscription_limit_and_user_deletion_revoke_feed(self, test_db):
        with db_write() as conn:
            conn.execute(
                "INSERT INTO users (id, username, password_hash, created_at) VALUES (1, 'user', 'x', '2026-01-01')"
            )
        service = CalendarSubscriptionService()
        tokens = [service.create(1, f"Feed {index}", "all", None, None)[1] for index in range(20)]
        with pytest.raises(OverflowError):
            service.create(1, "Overflow", "all", None, None)
        with db_write() as conn:
            conn.execute("DELETE FROM users WHERE id=1")
        assert all(service.render(token) is None for token in tokens)
