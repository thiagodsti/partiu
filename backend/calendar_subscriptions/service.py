from __future__ import annotations

import hashlib
import secrets
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from ..auth import can_access_trip
from ..database import db_conn, db_write
from ..trips.ical_service import IcalService
from .domain import CalendarSubscription
from .repository import CalendarSubscriptionRepository

FILTERS = ("flights", "stays", "segments", "car_rentals", "plan_items", "trip_overview")
DEFAULT_FILTERS = ("flights", "stays", "segments", "car_rentals", "plan_items")
MAX_SUBSCRIPTIONS = 20
PREFIX = "partiu_cal_"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class CalendarSubscriptionService:
    def __init__(self, repository: CalendarSubscriptionRepository | None = None) -> None:
        self.repo = repository or CalendarSubscriptionRepository()

    @staticmethod
    def _filters(value):
        result = tuple(f for f in FILTERS if f in value)
        if len(result) != len(value):
            raise ValueError("Event filters must be unique")
        return result

    @staticmethod
    def _validate_scope(scope, trip_id):
        if (scope == "trip" and (trip_id is None or not trip_id.strip())) or (
            scope != "trip" and trip_id is not None
        ):
            raise ValueError("A trip scope requires a trip ID, and other scopes forbid one")

    def list_for_user(self, user_id: int) -> list[CalendarSubscription]:
        with db_conn() as conn:
            return self.repo.list_for_user(conn, user_id)

    def create(
        self,
        user_id: int,
        name: str,
        scope: str,
        trip_id: str | None,
        filters: Sequence[str] | None,
    ) -> tuple[CalendarSubscription, str]:
        name = name.strip()
        if not name or len(name) > 100:
            raise ValueError("Name must contain 1 to 100 characters")
        self._validate_scope(scope, trip_id)
        selected = self._filters(DEFAULT_FILTERS if filters is None else filters)
        token = PREFIX + secrets.token_urlsafe(32)
        now = datetime.now(UTC).isoformat()
        with db_write() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone() is None:
                raise LookupError
            if scope == "trip" and (trip_id is None or not can_access_trip(trip_id, user_id, conn)):
                raise LookupError
            count = conn.execute(
                "SELECT count(*) FROM calendar_subscriptions WHERE user_id=?", (user_id,)
            ).fetchone()[0]
            if count >= MAX_SUBSCRIPTIONS:
                raise OverflowError
            sid = self.repo.insert(conn, user_id, name, _hash(token), scope, trip_id, selected, now)
            item = self.repo.get_for_user(conn, user_id, sid)
        assert item is not None
        return item, token

    def render(self, token: str) -> str | None:
        if (
            len(token) != len(PREFIX) + 43
            or not token.startswith(PREFIX)
            or any(
                c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
                for c in token[len(PREFIX) :]
            )
        ):
            return None
        with db_conn() as conn:
            conn.execute("BEGIN")
            item = self.repo.find_token(conn, _hash(token))
            if not item:
                return None
            if item.scope == "trip":
                rows = conn.execute(
                    "SELECT * FROM trips WHERE id=? AND (user_id=? OR EXISTS(SELECT 1 FROM trip_shares s WHERE s.trip_id=trips.id AND s.user_id=? AND s.status='accepted'))",
                    (item.trip_id, item.user_id, item.user_id),
                ).fetchall()
            elif item.scope == "owned":
                rows = conn.execute(
                    "SELECT * FROM trips WHERE user_id=?", (item.user_id,)
                ).fetchall()
            elif item.scope == "shared":
                rows = conn.execute(
                    "SELECT t.* FROM trips t WHERE t.user_id IS NOT ? AND EXISTS (SELECT 1 FROM trip_shares s WHERE s.trip_id=t.id AND s.user_id=? AND s.status='accepted')",
                    (item.user_id, item.user_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM trips WHERE user_id=? UNION SELECT t.* FROM trips t JOIN trip_shares s ON s.trip_id=t.id WHERE s.user_id=? AND s.status='accepted'",
                    (item.user_id, item.user_id),
                ).fetchall()
            from ..trips.mappers import row_to_trip

            trips = [row_to_trip(row) for row in rows]
            return IcalService().render_calendar(
                conn, trips, item.name, item.event_filters, subscription=True
            )

    def update(
        self, user_id: int, sid: int, changes: dict[str, Any]
    ) -> CalendarSubscription | None:
        with db_write() as conn:
            conn.execute("BEGIN IMMEDIATE")
            item = self.repo.get_for_user(conn, user_id, sid)
            if not item:
                return None
            name_value = changes.get("name", item.name)
            if name_value is None:
                raise ValueError("Name cannot be null")
            name = name_value.strip()
            scope = changes.get("scope", item.scope)
            if scope is None:
                raise ValueError("Scope cannot be null")
            trip_id = changes.get("trip_id", None if scope != item.scope else item.trip_id)
            filter_value = changes.get("event_filters", item.event_filters)
            if filter_value is None:
                raise ValueError("Event filters cannot be null")
            filters = self._filters(filter_value)
            if not name or len(name) > 100:
                raise ValueError("Name must contain 1 to 100 characters")
            self._validate_scope(scope, trip_id)
            if (
                scope == "trip"
                and (scope != item.scope or trip_id != item.trip_id)
                and (trip_id is None or not can_access_trip(trip_id, user_id, conn))
            ):
                raise LookupError
            self.repo.update(
                conn, sid, user_id, name, scope, trip_id, filters, datetime.now(UTC).isoformat()
            )
            return self.repo.get_for_user(conn, user_id, sid)

    def rotate(self, user_id: int, sid: int) -> tuple[CalendarSubscription, str] | None:
        token = PREFIX + secrets.token_urlsafe(32)
        with db_write() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not self.repo.rotate(
                conn, sid, user_id, _hash(token), datetime.now(UTC).isoformat()
            ):
                return None
            item = self.repo.get_for_user(conn, user_id, sid)
            assert item is not None
            return item, token

    def delete(self, user_id: int, sid: int) -> bool:
        with db_write() as conn:
            return self.repo.delete(conn, sid, user_id)
