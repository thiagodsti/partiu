"""Live presence and changes on a trip, as Server-Sent Events.

GET /api/trips/{trip_id}/live?page=plan|trip|today   — the stream (see dto.py)
"""

import asyncio
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from ..auth import can_access_trip, get_current_user
from ..database import db_conn
from .service import TooManyStreamsError, presence_service

router = APIRouter(tags=["presence"])

# A comment line this often keeps proxies from closing an idle stream, and is
# also when a closed client and a revoked share are noticed.
KEEPALIVE_SECONDS = 20.0
# A stream is closed after this long and the browser reconnects on its own,
# sending its Last-Event-ID, so nothing is missed: half-open connections a
# proxy or a sleeping phone left behind do not live for ever.
MAX_STREAM_SECONDS = 1800.0


def _allowed(trip_id: str, user_id: int) -> bool:
    with db_conn() as conn:
        return can_access_trip(trip_id, user_id, conn)


def _profile(user_id: int) -> tuple[str | None, str | None]:
    """The name others see and the photo's version (migration 0048)."""
    with db_conn() as conn:
        row = conn.execute(
            """SELECT display_name,
                      (SELECT updated_at FROM user_avatars a WHERE a.user_id = users.id) AS avatar
                 FROM users WHERE id = ?""",
            (user_id,),
        ).fetchone()
    return (row["display_name"], row["avatar"]) if row else (None, None)


def _frame(event: dict, revision: int | None) -> str:
    """An event; with an id only when it moves the stream's cursor (hello and
    changes). A presence event has none, so a reconnect right after it is not
    taken as having seen a change still on its way."""
    data = f"data: {json.dumps(event)}\n\n"
    return data if revision is None else f"id: {presence_service.event_id(revision)}\n{data}"


@router.get("/api/trips/{trip_id}/live")
async def live(
    trip_id: str,
    request: Request,
    page: Literal["trip", "plan", "today"] = Query(),
    # A page that closed its stream itself (tab hidden) and opens a new one has
    # no Last-Event-ID header to send; it passes the id here instead.
    last_event_id: str | None = Query(default=None, max_length=64),
    user: dict = Depends(get_current_user),
):
    if not await asyncio.to_thread(_allowed, trip_id, user["id"]):
        raise HTTPException(status_code=404, detail="Trip not found")
    try:
        name, avatar = await asyncio.to_thread(_profile, user["id"])
        sub = presence_service.subscribe(
            trip_id, user["id"], user["username"], page, display_name=name, avatar_version=avatar
        )
    except TooManyStreamsError:
        raise HTTPException(status_code=429, detail="Too many open pages")

    last_id = request.headers.get("last-event-id") or last_event_id

    async def stream():
        try:
            revision = presence_service.revision(trip_id)
            changed, by = presence_service.changed_by_others(trip_id, user["id"], last_id)
            hello = {
                "type": "hello",
                "viewers": presence_service.others(trip_id, user["id"]),
                "revision": revision,
                "changed": changed,
                "changed_by": by,
            }
            yield "retry: 3000\n" + _frame(hello, revision)
            ends = asyncio.get_running_loop().time() + MAX_STREAM_SECONDS
            while True:
                left = ends - asyncio.get_running_loop().time()
                if left <= 0:
                    return
                try:
                    event = await asyncio.wait_for(sub.queue.get(), min(KEEPALIVE_SECONDS, left))
                except TimeoutError:
                    event = None
                if await request.is_disconnected():
                    return
                # Access is checked again before anything is told: someone
                # taken off the trip stops hearing about it at once.
                if not await asyncio.to_thread(_allowed, trip_id, user["id"]):
                    yield "event: gone\ndata: {}\n\n"
                    return
                if event is None:
                    yield ": keepalive\n\n"
                    continue
                yield _frame(event, event.get("revision"))
        finally:
            presence_service.unsubscribe(sub)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
