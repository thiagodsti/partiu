import json
import sqlite3

from .domain import CalendarSubscription
from .mappers import from_row


class CalendarSubscriptionRepository:
    def list_for_user(self, conn: sqlite3.Connection, user_id: int) -> list[CalendarSubscription]:
        rows = conn.execute(
            "SELECT * FROM calendar_subscriptions WHERE user_id=? ORDER BY id", (user_id,)
        )
        return [from_row(row) for row in rows]

    def get_for_user(
        self, conn: sqlite3.Connection, user_id: int, sub_id: int
    ) -> CalendarSubscription | None:
        row = conn.execute(
            "SELECT * FROM calendar_subscriptions WHERE user_id=? AND id=?", (user_id, sub_id)
        ).fetchone()
        return from_row(row) if row else None

    def find_token(self, conn: sqlite3.Connection, token_hash: str) -> CalendarSubscription | None:
        row = conn.execute(
            "SELECT * FROM calendar_subscriptions WHERE token_hash=?", (token_hash,)
        ).fetchone()
        return from_row(row) if row else None

    def insert(
        self,
        conn: sqlite3.Connection,
        user_id: int,
        name: str,
        token_hash: str,
        scope: str,
        trip_id: str | None,
        filters: tuple[str, ...],
        now: str,
    ) -> int:
        cur = conn.execute(
            "INSERT INTO calendar_subscriptions(user_id,name,token_hash,scope,trip_id,event_filters,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (user_id, name, token_hash, scope, trip_id, json.dumps(filters), now, now),
        )
        assert cur.lastrowid is not None
        return cur.lastrowid

    def update(
        self,
        conn: sqlite3.Connection,
        sub_id: int,
        user_id: int,
        name: str,
        scope: str,
        trip_id: str | None,
        filters: tuple[str, ...],
        now: str,
    ) -> bool:
        cur = conn.execute(
            "UPDATE calendar_subscriptions SET name=?,scope=?,trip_id=?,event_filters=?,updated_at=? WHERE id=? AND user_id=?",
            (name, scope, trip_id, json.dumps(filters), now, sub_id, user_id),
        )
        return cur.rowcount == 1

    def rotate(
        self, conn: sqlite3.Connection, sub_id: int, user_id: int, token_hash: str, now: str
    ) -> bool:
        cur = conn.execute(
            "UPDATE calendar_subscriptions SET token_hash=?,updated_at=? WHERE id=? AND user_id=?",
            (token_hash, now, sub_id, user_id),
        )
        return cur.rowcount == 1

    def delete(self, conn: sqlite3.Connection, sub_id: int, user_id: int) -> bool:
        cur = conn.execute(
            "DELETE FROM calendar_subscriptions WHERE id=? AND user_id=?", (sub_id, user_id)
        )
        return cur.rowcount == 1
