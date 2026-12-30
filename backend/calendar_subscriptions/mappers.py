import json
import sqlite3

from .domain import CalendarSubscription, normalize_filters


def from_row(row: sqlite3.Row) -> CalendarSubscription:
    return CalendarSubscription(
        id=row["id"],
        user_id=row["user_id"],
        name=row["name"],
        token_hash=row["token_hash"],
        scope=row["scope"],
        trip_id=row["trip_id"],
        event_filters=normalize_filters(json.loads(row["event_filters"])),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
