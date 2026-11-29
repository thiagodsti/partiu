"""Presence on a trip.

POST   /api/trips/{trip_id}/presence   — heartbeat; answers who else is here and the trip's revision
DELETE /api/trips/{trip_id}/presence?tab=…   — leaving the page
"""

from fastapi import APIRouter, Depends, HTTPException, Query

from ..auth import can_access_trip, get_current_user
from ..database import db_conn
from .dto import HeartbeatDTO, PresenceDTO, ViewerDTO
from .service import HEARTBEAT_SECONDS, presence_service

router = APIRouter(tags=["presence"])
_PATH = "/api/trips/{trip_id}/presence"


def _check(trip_id: str, user: dict) -> None:
    with db_conn() as conn:
        if not can_access_trip(trip_id, user["id"], conn):
            raise HTTPException(status_code=404, detail="Trip not found")


@router.post(_PATH, response_model=PresenceDTO)
def heartbeat(trip_id: str, body: HeartbeatDTO, user: dict = Depends(get_current_user)):
    _check(trip_id, user)
    presence_service.beat(trip_id, user["id"], user["username"], body.tab, body.page)
    rev = presence_service.revision(trip_id)
    changed, by = presence_service.changed_by_others(
        trip_id, user["id"], body.since, body.generation
    )
    return PresenceDTO(
        viewers=[ViewerDTO(**v) for v in presence_service.others(trip_id, user["id"])],
        revision=rev.number,
        generation=presence_service.generation,
        changed_by_others=changed,
        changed_by=by,
        heartbeat_seconds=HEARTBEAT_SECONDS,
    )


@router.delete(_PATH, status_code=204)
def leave(
    trip_id: str,
    tab: str = Query(min_length=1, max_length=64),
    user: dict = Depends(get_current_user),
):
    # No access check needed to forget oneself; nothing is revealed.
    presence_service.leave(trip_id, user["id"], tab)
