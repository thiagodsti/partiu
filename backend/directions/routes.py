"""``POST /api/directions``: the way between the Today screen's places.

The browser cannot ask the router itself — it runs on the operator's network
and the page's CSP allows no such origin — so the server asks for it. Off
unless ``ROUTING_URL`` is set; ``/api/auth/me`` carries ``routing`` so the page
does not ask at all when it is off.
"""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ..auth import get_current_user
from ..integrations.directions import client
from ..limiter import limiter

router = APIRouter(prefix="/api/directions", tags=["directions"])

MAX_POINTS = 25


class PointDTO(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class DirectionsRequestDTO(BaseModel):
    points: list[PointDTO] = Field(min_length=2, max_length=MAX_POINTS)


class LegDTO(BaseModel):
    mode: str  # "walk" | "drive"
    coords: list[list[float]]
    distance_m: int
    duration_s: int


class DirectionsResponseDTO(BaseModel):
    available: bool
    # One per consecutive pair of points; null where there is no way (the map
    # keeps a straight line there).
    legs: list[LegDTO | None]


@router.post("", response_model=DirectionsResponseDTO)
@limiter.limit("60/minute")
def directions(
    request: Request, body: DirectionsRequestDTO, user: dict = Depends(get_current_user)
):
    points = [(p.lat, p.lon) for p in body.points]
    if not client.is_configured():
        return DirectionsResponseDTO(available=False, legs=[None] * (len(points) - 1))
    found = client.legs(points)
    return DirectionsResponseDTO(available=True, legs=[LegDTO(**f) if f else None for f in found])
