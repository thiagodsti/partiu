"""Bumps a trip's revision after every successful write under it.

One place for every feature: the planner, day notes, stays, legs, expenses,
documents… anything mounted at ``/api/trips/{id}/…`` (or the trip itself)
counts, including routes added later. The heartbeat is excluded — being on a
page is not a change.
"""

import re

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from .service import presence_service

_TRIP_PATH = re.compile(r"^/api/trips/([^/]+)(?:/|$)")
# A flight is edited at /api/flights/{id}, not under its trip; it is on the
# planner all the same.
_FLIGHT_PATH = re.compile(r"^/api/flights/([^/]+)(?:/|$)")
_WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class RevisionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method not in _WRITES:
            return await call_next(request)
        path = request.url.path
        trips: set[str] = set()
        flight = _FLIGHT_PATH.match(path)
        if flight:
            # Read before the write too: a delete or an ungroup takes the
            # flight away from the trip it was on.
            trips |= _flight_trips(flight.group(1))
        response = await call_next(request)
        if response.status_code >= 400:
            return response
        m = _TRIP_PATH.match(path)
        if m and not path.rstrip("/").endswith("/presence"):
            trips.add(m.group(1))
        if flight:
            trips |= _flight_trips(flight.group(1))
        if trips:
            user_id, username = _who(request)
            for trip_id in trips:
                presence_service.bump(trip_id, user_id, username)
        return response


def _flight_trips(flight_id: str) -> set[str]:
    from ..database import db_conn

    with db_conn() as conn:
        row = conn.execute("SELECT trip_id FROM flights WHERE id = ?", (flight_id,)).fetchone()
    return {row["trip_id"]} if row and row["trip_id"] else set()


def _who(request: Request) -> tuple[int | None, str | None]:
    from ..auth.session import resolve_user_id
    from ..database import db_conn

    try:
        user_id = resolve_user_id(request)
    except Exception:  # noqa: BLE001 - an unknown author is still a change
        return None, None
    with db_conn() as conn:
        row = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    return user_id, (row["username"] if row else None)
