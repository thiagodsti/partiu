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
_WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class RevisionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if request.method not in _WRITES or response.status_code >= 400:
            return response
        path = request.url.path
        m = _TRIP_PATH.match(path)
        if not m or path.rstrip("/").endswith("/presence"):
            return response
        user_id, username = _who(request)
        presence_service.bump(m.group(1), user_id, username)
        return response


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
