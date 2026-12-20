"""A trip's main destination, from its flights.

The last arrival names it on a one-way trip, but on a round trip the last
arrival is the traveller's own origin: a trip from Stockholm to Florianópolis
and back would read "Stockholm → Stockholm" on its card and look up a photo of
home. Both the email grouping (which names new trips) and the span recompute
(which runs after every flight, stay, segment or car rental change) use this,
so editing a trip by hand can't undo what grouping worked out.
"""

from datetime import UTC, datetime, timedelta

# A stop shorter than this is a connection, not somewhere the traveller went.
CONNECTION_THRESHOLD = timedelta(hours=24)


def _dt_from_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def main_destination(flights: list[dict], origin: str) -> str:
    """The main destination of flights sorted by departure.

    For a one-way trip (ARN → FRA → GRU), the last arrival (GRU).
    For a round trip (ARN → GRU → ARN), the first place the traveller stays
    24h+ before heading on.
    """
    if not flights:
        return origin

    last_arrival = flights[-1].get("arrival_airport", "")

    if last_arrival != origin:
        return last_arrival

    for i in range(len(flights) - 1):
        arr_dt = _dt_from_iso(flights[i].get("arrival_datetime"))
        dep_dt = _dt_from_iso(flights[i + 1].get("departure_datetime"))
        if arr_dt and dep_dt:
            arr_airport = flights[i].get("arrival_airport", "")
            if dep_dt - arr_dt >= CONNECTION_THRESHOLD and arr_airport != origin:
                return arr_airport

    mid = (len(flights) - 1) // 2
    arr = flights[mid].get("arrival_airport", "")
    return arr if arr != origin else (flights[0].get("arrival_airport", "") or origin)
