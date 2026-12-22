"""``GET /api/weather``: the Today screen's forecast for today and tomorrow.

Asked through the server rather than by the browser, like the directions: the
page's CSP allows no third-party API, the answer is cached for everyone, and
only a rounded coordinate leaves the server. ``/api/auth/me`` carries
``weather`` so the page does not ask when it is off (``WEATHER_URL`` empty).
"""

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from ..auth import get_current_user
from ..integrations.weather import client
from ..limiter import limiter

router = APIRouter(prefix="/api/weather", tags=["weather"])


class WeatherDayDTO(BaseModel):
    date: str  # YYYY-MM-DD, in the place's own timezone
    code: int  # WMO weather code
    max_c: int
    min_c: int
    rain_chance: int | None  # percent


class WeatherHourDTO(BaseModel):
    time: str  # YYYY-MM-DDTHH:00, wall clock at the place
    code: int
    temp_c: int
    rain_chance: int | None


class WeatherResponseDTO(BaseModel):
    available: bool
    days: list[WeatherDayDTO]
    # Hour by hour over the same days: the Today screen puts the weather beside
    # each item with a time.
    hours: list[WeatherHourDTO] = []


@router.get("", response_model=WeatherResponseDTO)
@limiter.limit("60/minute")
def weather(
    request: Request,
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    user: dict = Depends(get_current_user),
):
    # A plain ``def``: FastAPI runs it in its thread pool, so a slow forecast
    # service never holds up the event loop the live streams share.
    if not client.is_configured():
        return WeatherResponseDTO(available=False, days=[])
    answer = client.forecast(lat, lon)
    if answer is None:
        return WeatherResponseDTO(available=True, days=[])
    return WeatherResponseDTO(
        available=True,
        days=[WeatherDayDTO(**d) for d in answer["days"]],
        hours=[WeatherHourDTO(**h) for h in answer["hours"]],
    )
