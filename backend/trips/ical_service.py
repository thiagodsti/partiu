"""Serialize authenticated trip downloads and privacy-limited calendar feeds.

Downloads retain their floating local reservation times, details and alarms.
Feeds use UTC for known reservation instants and omit private details and alarms.
Timed planner activities use their own coordinates or a unique time zone from
stops and stays on that trip day. Unresolved local times remain floating.
"""

import json
from datetime import UTC, date, datetime, timedelta
from functools import cache
from zoneinfo import ZoneInfo

from .errors import TripError
from .repository import TripRepository

# RFC 5545 caps a content line at 75 octets, continuation lines starting with a
# space. Day-planner notes run to 10,000 characters, so folding is not optional
# here the way it nearly was for flight-sized fields.
_MAX_LINE_OCTETS = 75


def _calendar_header(name: str, *, subscription: bool) -> list[str]:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Partiu//Trip Export//EN",
        "CALSCALE:GREGORIAN",
    ]
    if not subscription:
        lines.append("METHOD:PUBLISH")
    lines.append(f"X-WR-CALNAME:{_escape(name)}")
    return lines


def _event_header(uid: str, timestamp: str) -> list[str]:
    return ["BEGIN:VEVENT", f"UID:{uid}@partiu", f"DTSTAMP:{timestamp}"]


def _serialize_calendar(lines: list[str]) -> str:
    return "\r\n".join(_fold(line) for line in [*lines, "END:VCALENDAR"]) + "\r\n"


def _escape(text: str) -> str:
    """Escape a value for an iCalendar TEXT field (RFC 5545 §3.3.11).

    Backslash first, or it would double-escape the ones added afterwards.
    Unescaped commas and semicolons silently split a field into a value list,
    which is how a note reading "Beijing, then Xi'an" would corrupt the file.
    """
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def _fold(line: str) -> str:
    """Fold one content line to 75 octets per RFC 5545 §3.1.

    Splitting counts octets but must not cut a multi-byte character in half, so
    the encoded form is walked rather than the string.
    """
    encoded = line.encode("utf-8")
    if len(encoded) <= _MAX_LINE_OCTETS:
        return line

    chunks: list[str] = []
    start = 0
    limit = _MAX_LINE_OCTETS
    while start < len(encoded):
        end = min(start + limit, len(encoded))
        # Back off while `end` sits *inside* a character — that is, while the
        # byte the next chunk would start with is a continuation byte (10xxxxxx).
        # Testing encoded[end - 1] instead looks equivalent and is not: it stops
        # on a lead byte, leaving that character's tail bytes behind and eating
        # the character.
        while end < len(encoded) and (encoded[end] & 0xC0) == 0x80:
            end -= 1
        if end <= start:  # a single character wider than the remaining budget
            end = min(start + limit, len(encoded))
            while end < len(encoded) and (encoded[end] & 0xC0) == 0x80:
                end += 1
        chunks.append(encoded[start:end].decode("utf-8"))
        start = end
        limit = _MAX_LINE_OCTETS - 1  # continuation lines lose one octet to the space
    return "\r\n ".join(chunks)


def _floating(dt_str: str, tz_name: str | None) -> str | None:
    """The stored UTC instant as local wall clock in ``tz_name``, floating.

    Returns None when the zone is missing or unknown, so the caller falls back
    to UTC rather than print some other zone's clock as if it were local.
    """
    if not tz_name:
        return None
    try:
        dt = datetime.fromisoformat(dt_str)
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    try:
        return dt.astimezone(ZoneInfo(tz_name)).strftime("%Y%m%dT%H%M%S")
    except (KeyError, OverflowError, ValueError, TypeError):
        # KeyError covers ZoneInfoNotFoundError for a zone this host lacks.
        return None


def _plus_minutes(stamp: str, minutes: int) -> str:
    """Shift a DTSTART value forward, for a zero-length event that several
    clients would otherwise render as nothing at all.

    Takes either form and returns the same one: the UTC ``...Z`` stamp or the
    floating one. Parsing only the UTC form would leave a floating stamp
    untouched — silently reintroducing the zero-length event.
    """
    fmt = "%Y%m%dT%H%M%SZ" if stamp.endswith("Z") else "%Y%m%dT%H%M%S"
    try:
        parsed = datetime.strptime(stamp, fmt)
    except (OverflowError, ValueError, TypeError):
        return stamp
    try:
        return (parsed + timedelta(minutes=minutes)).strftime(fmt)
    except OverflowError:
        return stamp


def _parse_day_content(raw: str) -> tuple[str, list[dict]]:
    """Return (note, items) from a stored day-note payload.

    Mirrors the frontend's parseContent, including the legacy shapes: the
    current format is ``{"note": ..., "items": [...]}``, older rows hold a block
    array, and the oldest hold plain text.
    """
    if not raw:
        return "", []
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return raw, []

    if isinstance(parsed, dict):
        items = parsed.get("items")
        return parsed.get("note") or "", items if isinstance(items, list) else []
    if isinstance(parsed, list):
        note = ""
        items: list[dict] = []
        for block in parsed:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                note = block.get("value") or ""
            elif block.get("type") == "checklist" and isinstance(block.get("items"), list):
                items = block["items"]
        return note, items
    return "", []


class IcalService:
    def __init__(self, repository: TripRepository | None = None):
        self._repository = repository or TripRepository()

    def export_ical(self, trip_id: str, user_id: int) -> tuple[str, str]:
        """Return (ics_content, filename)."""
        if not self._can_access(trip_id, user_id):
            raise TripError("Trip not found", 404)
        trip = self._repository.get_by_id(trip_id)
        if trip is None:
            raise TripError("Trip not found", 404)
        from ..car_rentals.repository import CarRentalRepository
        from ..day_notes.repository import DayNoteRepository
        from ..segments.repository import SegmentRepository
        from ..stays.repository import StayRepository

        flights = self._repository.get_flights_for_trip(trip_id)
        segments = SegmentRepository().list_for_trip(trip_id)
        stays = StayRepository().list_for_trip(trip_id)
        car_rentals = CarRentalRepository().list_for_trip(trip_id)
        day_notes = DayNoteRepository().list_for_trip(trip_id)

        trip_name = trip.name or "Trip"
        safe_name = "".join(c if c.isalnum() or c in "-_ " else "" for c in trip_name).strip()
        content = self._render_static(
            trip_id, trip_name, flights, segments, stays, car_rentals, day_notes
        )
        return content, f"{safe_name or trip_id}.ics"

    def render_calendar(self, conn, trips, name: str, event_filters) -> str:
        """Render caller-authorized trip rows within the caller's read snapshot."""
        return self._render_subscription(conn, trips, name, event_filters)

    def _render_static(self, trip_id, name, flights, segments, stays, car_rentals, day_notes):
        now_utc = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        trip_name = name or "Trip"

        lines = _calendar_header(trip_name, subscription=False)

        def _timed(dt_str: str | None, tz_name: str | None) -> str:
            """DTSTART/DTEND value: local wall clock where the zone is known,
            UTC where it is not. See the module docstring for why."""
            if not dt_str:
                return now_utc
            return _floating(dt_str, tz_name) or _to_ical_dt(dt_str)

        def _to_ical_dt(dt_str: str) -> str:
            try:
                dt = datetime.fromisoformat(dt_str)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
            except (ValueError, TypeError):
                return now_utc

        # Trip span — every dated thing on the trip, so a trip whose middle is a
        # train is not cut short at its last flight.
        all_dates = [f["departure_datetime"] for f in flights if f["departure_datetime"]]
        all_dates += [f["arrival_datetime"] for f in flights if f["arrival_datetime"]]
        all_dates += [s.departure_datetime for s in segments if s.departure_datetime]
        all_dates += [s.arrival_datetime for s in segments if s.arrival_datetime]
        all_dates += [s.check_in_datetime for s in stays if s.check_in_datetime]
        all_dates += [s.check_out_datetime for s in stays if s.check_out_datetime]
        all_dates += [r.pickup_datetime for r in car_rentals if r.pickup_datetime]
        all_dates += [r.dropoff_datetime for r in car_rentals if r.dropoff_datetime]
        if all_dates:
            try:
                parsed = [datetime.fromisoformat(d) for d in all_dates]
                parsed = [d.replace(tzinfo=UTC) if d.tzinfo is None else d for d in parsed]
                span_start = (
                    min(parsed).astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
                )
                span_end = (
                    max(parsed)
                    .astimezone(UTC)
                    .replace(hour=23, minute=59, second=59, microsecond=0)
                )
                lines += _event_header(f"{trip_id}-span", now_utc) + [
                    f"DTSTART:{span_start.strftime('%Y%m%dT%H%M%SZ')}",
                    f"DTEND:{span_end.strftime('%Y%m%dT%H%M%SZ')}",
                    f"SUMMARY:{_escape(trip_name)}",
                    "TRANSP:TRANSPARENT",
                    "END:VEVENT",
                ]
            except (ValueError, TypeError):
                pass

        for flight in flights:
            dep_str = flight["departure_datetime"]
            arr_str = flight["arrival_datetime"]

            # Each end in its own airport's local time: the outbound reads as
            # the origin prints it, the flight home as the destination does.
            dep_ical = _timed(dep_str, flight.get("departure_timezone"))
            arr_ical = _timed(arr_str, flight.get("arrival_timezone"))

            flight_number = flight["flight_number"] or ""
            dep_airport = flight["departure_airport"] or ""
            arr_airport = flight["arrival_airport"] or ""

            desc_parts = []
            for label, value in (
                ("Booking Ref", flight["booking_reference"]),
                ("Passenger", flight["passenger_name"]),
                ("Seat", flight["seat"]),
                ("Class", flight["cabin_class"]),
                ("Aircraft", flight["aircraft_type"]),
            ):
                if value:
                    desc_parts.append(f"{label}: {value}")

            lines += _event_header(flight["id"], now_utc) + [
                f"DTSTART:{dep_ical}",
                f"DTEND:{arr_ical}",
                f"SUMMARY:{_escape(f'{flight_number}: {dep_airport} → {arr_airport}')}",
                f"LOCATION:{_escape(f'{dep_airport} → {arr_airport}')}",
            ]
            if desc_parts:
                lines.append(f"DESCRIPTION:{_escape(chr(10).join(desc_parts))}")
            lines += [
                "BEGIN:VALARM",
                "TRIGGER:-PT1H",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_escape(f'{flight_number} departs in 1 hour')}",
                "END:VALARM",
                "END:VEVENT",
            ]

        lines += self._segment_events(segments, now_utc, _timed)
        lines += self._stay_events(stays, now_utc, _timed)
        lines += self._car_rental_events(car_rentals, now_utc, _timed)
        lines += self._day_note_events(trip_id, day_notes, now_utc)

        return _serialize_calendar(lines)

    def _render_subscription(self, conn, trips, name, event_filters):
        """Render only explicitly allowed fields from the caller's snapshot."""
        from ..airports.timezone import get_timezone_for_coords, localize_naive_to_utc

        lines = _calendar_header(name, subscription=True)
        trips_by_id = {trip.id: trip for trip in trips}
        ids = sorted(trips_by_id)
        trips = [trips_by_id[trip_id] for trip_id in ids]

        def stamp(value, *, metadata=False):
            try:
                dt = datetime.fromisoformat(value)
                return (
                    dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
                ).strftime("%Y%m%dT%H%M%SZ")
            except (OverflowError, TypeError, ValueError):
                return "19700101T000000Z" if metadata else None

        def event(row, suffix, start, end, summary, location="", all_day=False, updated=None):
            if not start or (all_day and (not end or end <= start)):
                return
            if end and not all_day and end <= start:
                end = None
            created = stamp(row["created_at"], metadata=True)
            updated = updated or stamp(row["updated_at"] or row["created_at"], metadata=True)
            lines.extend(
                _event_header(f"{row['id']}{suffix}", updated)
                + [
                    f"CREATED:{created}",
                    f"LAST-MODIFIED:{updated}",
                    f"DTSTART{';VALUE=DATE' if all_day else ''}:{start}",
                ]
            )
            if end:
                lines.append(f"DTEND{';VALUE=DATE' if all_day else ''}:{end}")
            lines.append(f"SUMMARY:{_escape(summary)}")
            if location:
                lines.append(f"LOCATION:{_escape(location)}")
            if "status" in row.keys() and row["status"] in ("cancelled", "canceled"):
                lines.append("STATUS:CANCELLED")
            if all_day:
                lines.append("TRANSP:TRANSPARENT")
            lines.append("END:VEVENT")

        def day(value, extra=0):
            try:
                return (date.fromisoformat(value) + timedelta(days=extra)).strftime("%Y%m%d")
            except (OverflowError, TypeError, ValueError):
                return None

        fields = {
            "flights": "id, trip_id, created_at, updated_at, status, departure_airport, arrival_airport, departure_datetime, arrival_datetime, departure_timezone, arrival_timezone, flight_number, airline_name",
            "trip_segments": "id, trip_id, created_at, updated_at, type, operator, number, departure_place, arrival_place, departure_datetime, arrival_datetime, departure_timezone, arrival_timezone",
            "trip_stays": "id, trip_id, created_at, updated_at, name, address, timezone, check_in_date, check_out_date, check_in_datetime, check_out_datetime",
            "trip_plan_stops": "id, trip_id, created_at, updated_at, lat, lon, start_date, end_date",
            "trip_car_rentals": "id, trip_id, created_at, updated_at, vendor, pickup_place, pickup_address, pickup_date, pickup_datetime, dropoff_place, dropoff_address, dropoff_date, dropoff_datetime",
            "trip_plan_items": "id, trip_id, created_at, updated_at, status, date, time, title, place_name, lat, lon",
        }

        row_cache = {}

        def rows(table):
            if table in row_cache:
                return row_cache[table]
            result = []
            for i in range(0, len(ids), 500):
                batch = ids[i : i + 500]
                placeholders = ",".join("?" for _ in batch)
                result.extend(
                    conn.execute(
                        f"SELECT {fields[table]} FROM {table} WHERE trip_id IN ({placeholders}) ORDER BY trip_id, id",
                        batch,
                    ).fetchall()
                )
            row_cache[table] = result
            return result

        if "trip_overview" in event_filters:
            dates = {
                trip.id: [
                    normalized
                    for d in (trip.planned_start_date, trip.planned_end_date)
                    if (normalized := day(d))
                ]
                for trip in trips
            }
            overview_modified = {
                trip.id: stamp(trip.updated_at or trip.created_at, metadata=True) for trip in trips
            }

            def local_day(value, zone):
                if not value:
                    return None
                local = _floating(value, zone)
                if local:
                    return f"{local[:4]}-{local[4:6]}-{local[6:8]}"
                try:
                    utc = stamp(value)
                    return f"{utc[:4]}-{utc[4:6]}-{utc[6:8]}" if utc else None
                except ValueError:
                    return None

            for table, pairs in (
                (
                    "flights",
                    (
                        ("departure_datetime", "departure_timezone"),
                        ("arrival_datetime", "arrival_timezone"),
                    ),
                ),
                (
                    "trip_segments",
                    (
                        ("departure_datetime", "departure_timezone"),
                        ("arrival_datetime", "arrival_timezone"),
                    ),
                ),
                ("trip_stays", (("check_in_date", None), ("check_out_date", None))),
                ("trip_car_rentals", (("pickup_date", None), ("dropoff_date", None))),
            ):
                for row in rows(table):
                    if table == "flights" and row["status"] in ("cancelled", "canceled"):
                        continue
                    for field, zone in pairs:
                        value = local_day(row[field], row[zone]) if zone else row[field]
                        if normalized := day(value):
                            dates[row["trip_id"]].append(normalized)
            for row in rows("trip_plan_items"):
                if row["status"] in ("booked", "done"):
                    if normalized := day(row["date"]):
                        dates[row["trip_id"]].append(normalized)
                        changed = stamp(row["updated_at"] or row["created_at"], metadata=True)
                        overview_modified[row["trip_id"]] = max(
                            overview_modified[row["trip_id"]], changed
                        )
            for trip in trips:
                span = dates[trip.id]
                if span:
                    event(
                        {
                            "id": trip.id,
                            "created_at": trip.created_at,
                            "updated_at": overview_modified[trip.id],
                        },
                        "-span",
                        day(min(span)),
                        day(max(span), 1),
                        trip.name or "Trip",
                        all_day=True,
                    )

        if "flights" in event_filters:
            for r in rows("flights"):
                route = f"{r['departure_airport']} → {r['arrival_airport']}"
                event(
                    r,
                    "",
                    stamp(r["departure_datetime"]),
                    stamp(r["arrival_datetime"]),
                    f"{r['airline_name'] or ''} {r['flight_number']}: {route}".strip(),
                    route,
                )
        if "segments" in event_filters:
            for r in rows("trip_segments"):
                route = f"{r['departure_place']} → {r['arrival_place']}"
                event(
                    r,
                    "",
                    stamp(r["departure_datetime"]),
                    stamp(r["arrival_datetime"]),
                    f"{' '.join(p for p in (r['operator'], r['number']) if p) or r['type']}: {route}",
                    route,
                )

        @cache
        def valid_zone(value):
            if not value:
                return None
            try:
                ZoneInfo(value)
            except (KeyError, TypeError, ValueError):
                return None
            return value

        @cache
        def coords_zone(lat, lon):
            if lat is None or lon is None:
                return None
            try:
                latitude, longitude = float(lat), float(lon)
            except (TypeError, ValueError):
                return None
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                return None
            return valid_zone(get_timezone_for_coords(latitude, longitude))

        @cache
        def zone_evidence():
            evidence_by_trip = {}
            for stop in rows("trip_plan_stops"):
                start, end = day(stop["start_date"]), day(stop["end_date"])
                zone = coords_zone(stop["lat"], stop["lon"])
                if start and end and zone:
                    evidence_by_trip.setdefault(stop["trip_id"], []).append(
                        (start, end, zone, stop)
                    )
            for stay in rows("trip_stays"):
                start, end = day(stay["check_in_date"]), day(stay["check_out_date"])
                zone = valid_zone(stay["timezone"])
                if start and end and zone:
                    evidence_by_trip.setdefault(stay["trip_id"], []).append(
                        (start, end, zone, stay)
                    )
            return evidence_by_trip

        def item_zone(item, item_day):
            evidence = [
                (zone, row)
                for start, end, zone, row in zone_evidence().get(item["trip_id"], ())
                if start <= item_day <= end
            ]
            zones = {zone for zone, _ in evidence}
            # A travel day can match locations on both sides of a timezone boundary.
            # Without one unambiguous zone, keep the item's wall time floating.
            zone = next(iter(zones)) if len(zones) == 1 else None
            trip = trips_by_id.get(item["trip_id"])
            changed = [stamp(item["updated_at"] or item["created_at"], metadata=True)]
            changed.extend(
                stamp(row["updated_at"] or row["created_at"], metadata=True)
                for _, row in evidence
            )
            if trip:
                changed.append(stamp(trip.updated_at or trip.created_at, metadata=True))
            return zone, max(changed)

        if "stays" in event_filters:
            for r in rows("trip_stays"):
                where = r["address"] or r["name"]
                for suffix, field, date_field, title in (
                    ("-checkin", "check_in_datetime", "check_in_date", "Check in"),
                    ("-checkout", "check_out_datetime", "check_out_date", "Check out"),
                ):
                    if r[field] and (at := stamp(r[field])):
                        event(r, suffix, at, _plus_minutes(at, 30), f"{title}: {r['name']}", where)
                    elif at_day := day(r[date_field]):
                        event(
                            r,
                            suffix,
                            at_day,
                            day(r[date_field], 1),
                            f"{title}: {r['name']}",
                            where,
                            True,
                        )
        if "stay_banners" in event_filters:
            for r in rows("trip_stays"):
                where = r["address"] or r["name"]
                event(
                    r,
                    "",
                    day(r["check_in_date"]),
                    day(r["check_out_date"], 1),
                    r["name"],
                    where,
                    True,
                )
        if "car_rentals" in event_filters:
            for r in rows("trip_car_rentals"):
                start, end = day(r["pickup_date"]), day(r["dropoff_date"])
                if start and end and end > start:
                    event(
                        r,
                        "",
                        start,
                        day(r["dropoff_date"], 1),
                        r["vendor"],
                        r["pickup_place"],
                        True,
                    )
                for suffix, field, place, title in (
                    ("-pickup", "pickup_datetime", "pickup_place", "Pick up car"),
                    ("-dropoff", "dropoff_datetime", "dropoff_place", "Return car"),
                ):
                    if r[field] and (at := stamp(r[field])):
                        event(
                            r,
                            suffix,
                            at,
                            _plus_minutes(at, 30),
                            f"{title}: {r['vendor']}",
                            r[place.replace("_place", "_address")] or r[place],
                        )
        plan_filters = set(event_filters).intersection(
            {"plan_items", "booked_items", "completed_items"}
        )
        if plan_filters:
            for r in rows("trip_plan_items"):
                selected = (
                    ("plan_items" in plan_filters and r["status"] in ("booked", "done"))
                    or ("booked_items" in plan_filters and r["status"] == "booked")
                    or ("completed_items" in plan_filters and r["status"] == "done")
                )
                if not selected or not r["date"]:
                    continue
                if r["time"]:
                    value = f"{r['date']}T{r['time']}"
                    try:
                        wall_time = datetime.fromisoformat(value)
                    except (OverflowError, ValueError):
                        continue
                    item_day = day(r["date"])
                    own_zone = coords_zone(r["lat"], r["lon"])
                    if own_zone:
                        tz, updated = own_zone, None
                    else:
                        tz, updated = item_zone(r, item_day)
                    try:
                        at = (
                            stamp(localize_naive_to_utc(wall_time, tz).isoformat())
                            if tz or wall_time.tzinfo is not None
                            else wall_time.strftime("%Y%m%dT%H%M%S")
                        )
                    except (OverflowError, ValueError):
                        continue
                    event(
                        r,
                        "",
                        at,
                        None,
                        r["title"],
                        r["place_name"] or "",
                        updated=updated,
                    )
                else:
                    event(
                        r,
                        "",
                        day(r["date"]),
                        day(r["date"], 1),
                        r["title"],
                        r["place_name"] or "",
                        True,
                    )
        return _serialize_calendar(lines)

    @staticmethod
    def _segment_events(segments, now_utc: str, timed) -> list[str]:
        """Timed events for train/bus/ferry/car legs."""
        lines: list[str] = []
        for s in segments:
            label = " ".join(p for p in (s.operator, s.number) if p) or s.type.capitalize()
            route = f"{s.departure.name} → {s.arrival.name}"

            desc_parts = [f"Type: {s.type.capitalize()}"]
            for field_label, value in (
                ("Booking Ref", s.booking_reference),
                ("Seat", s.seat),
                ("Notes", s.notes),
            ):
                if value:
                    desc_parts.append(f"{field_label}: {value}")

            lines += _event_header(s.id, now_utc) + [
                f"DTSTART:{timed(s.departure_datetime, s.departure.timezone)}",
                f"DTEND:{timed(s.arrival_datetime, s.arrival.timezone)}",
                f"SUMMARY:{_escape(f'{label}: {route}')}",
                f"LOCATION:{_escape(route)}",
                f"DESCRIPTION:{_escape(chr(10).join(desc_parts))}",
                "BEGIN:VALARM",
                "TRIGGER:-PT1H",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_escape(f'{label} departs in 1 hour')}",
                "END:VALARM",
                "END:VEVENT",
            ]
        return lines

    @staticmethod
    def _stay_events(stays, now_utc: str, timed) -> list[str]:
        """Two events per stay: an all-day block, and a timed check-out reminder.

        The block is all-day rather than a single timed event spanning several
        nights, because that is what a booking is — "14-18 October" at the
        property, not an instant-to-instant interval a viewer in another zone
        would see shifted. Its ``DTEND`` is the check-out date **plus one day**:
        DTEND is exclusive on an all-day event, so without the extra day the
        block stops the night before check-out and the morning you are still
        there falls outside it.

        The reminder is separate because the block cannot carry a useful alarm —
        an alarm on an all-day event fires at midnight in whatever zone the
        client picks. Check-out is the deadline people actually miss, so it gets
        its own 30-minute timed event an hour ahead of which the alarm fires.

        ``LOCATION`` prefers the street address over the property name: it is
        what makes the entry tappable through to a maps app, which is most of
        the value of having the stay in the calendar at all.
        """
        lines: list[str] = []
        for stay in stays:
            where = stay.place.address or stay.place.name
            nights = stay.nights

            desc_parts = [f"Type: {stay.kind.capitalize()}"]
            if nights is not None:
                desc_parts.append(f"Nights: {nights}")
            for field_label, value in (
                ("Address", stay.place.address),
                ("Booking Ref", stay.booking_reference),
                ("Confirmation", stay.confirmation),
                ("Contact", stay.contact),
                ("Room", stay.room_type),
                ("Guests", stay.guests),
                ("Notes", stay.notes),
            ):
                if value:
                    desc_parts.append(f"{field_label}: {value}")
            description = _escape(chr(10).join(desc_parts))

            try:
                check_in_day = date.fromisoformat(stay.check_in_date)
                check_out_day = date.fromisoformat(stay.check_out_date)
            except (ValueError, TypeError):
                continue

            block = _event_header(stay.id, now_utc) + [
                f"DTSTART;VALUE=DATE:{check_in_day.strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{(check_out_day + timedelta(days=1)).strftime('%Y%m%d')}",
                f"SUMMARY:{_escape(stay.place.name)}",
                f"LOCATION:{_escape(where)}",
                f"DESCRIPTION:{description}",
            ]
            # GEO is only meaningful with real coordinates; a hand-typed place
            # has none and must not be pinned at (0, 0) off West Africa.
            if stay.place.lat is not None and stay.place.lon is not None:
                block.append(f"GEO:{stay.place.lat};{stay.place.lon}")
            block += ["TRANSP:TRANSPARENT", "END:VEVENT"]
            lines += block

            if stay.check_out_datetime:
                check_out_at = timed(stay.check_out_datetime, stay.place.timezone)
                lines += _event_header(f"{stay.id}-checkout", now_utc) + [
                    f"DTSTART:{check_out_at}",
                    f"DTEND:{_plus_minutes(check_out_at, 30)}",
                    f"SUMMARY:{_escape(f'Check out: {stay.place.name}')}",
                    f"LOCATION:{_escape(where)}",
                    "BEGIN:VALARM",
                    "TRIGGER:-PT1H",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:{_escape(f'Check out of {stay.place.name} in 1 hour')}",
                    "END:VALARM",
                    "END:VEVENT",
                ]
        return lines

    @staticmethod
    def _car_rental_events(rentals, now_utc: str, timed) -> list[str]:
        """Up to three events per rental: both counter appointments, and — only
        when the rental spans more than one day — an all-day context block.

        **Both ends get a timed event with an alarm**, which is where this
        differs from a stay. A stay gets one, for check-out, because check-in has
        no hard deadline: the property holds the room. A rental counter has a
        deadline at each end — Sixt's own confirmation says the agreed pickup
        time is binding with sixty minutes of courtesy, and a late return is
        charged — so both are appointments worth an alarm.

        The all-day block is **suppressed for a same-day rental**. One of the
        three measured bookings was collected at 08:00 and returned at 12:30 the
        same day, and an all-day band over a four-hour hire says nothing the two
        timed events have not already said. It is TRANSP:TRANSPARENT when drawn,
        because holding a car does not make you busy.

        ``LOCATION`` prefers the counter's street address over its name, for the
        reason `_stay_events` gives: it is what makes the entry tappable through
        to a maps app.
        """
        lines: list[str] = []
        for rental in rentals:
            pickup_where = rental.pickup.address or rental.pickup.name
            dropoff_where = rental.dropoff.address or rental.dropoff.name
            route = (
                f"{rental.pickup.name} → {rental.dropoff.name}"
                if rental.is_one_way
                else rental.pickup.name
            )

            desc_parts = [f"Vendor: {rental.vendor}"]
            if rental.days is not None:
                desc_parts.append(f"Days: {rental.days}")
            for field_label, value in (
                ("Vehicle", rental.vehicle),
                ("Pick-up", pickup_where),
                ("Drop-off", dropoff_where),
                ("Booking Ref", rental.booking_reference),
                ("Driver", rental.driver_name),
                ("Notes", rental.notes),
            ):
                if value:
                    desc_parts.append(f"{field_label}: {value}")
            description = _escape(chr(10).join(desc_parts))

            try:
                pickup_day = date.fromisoformat(rental.pickup_date)
                dropoff_day = date.fromisoformat(rental.dropoff_date)
            except (ValueError, TypeError):
                continue

            if dropoff_day > pickup_day:
                block = _event_header(rental.id, now_utc) + [
                    f"DTSTART;VALUE=DATE:{pickup_day.strftime('%Y%m%d')}",
                    # DTEND is exclusive on an all-day event, so the day the car
                    # is handed back needs the extra day to be inside the block.
                    f"DTEND;VALUE=DATE:{(dropoff_day + timedelta(days=1)).strftime('%Y%m%d')}",
                    f"SUMMARY:{_escape(f'{rental.vendor}: {route}')}",
                    f"LOCATION:{_escape(pickup_where)}",
                    f"DESCRIPTION:{description}",
                ]
                if rental.pickup.lat is not None and rental.pickup.lon is not None:
                    block.append(f"GEO:{rental.pickup.lat};{rental.pickup.lon}")
                block += ["TRANSP:TRANSPARENT", "END:VEVENT"]
                lines += block

            for suffix, summary, when, tz_name, where in (
                (
                    "pickup",
                    f"Pick up car: {rental.vendor}",
                    rental.pickup_datetime,
                    rental.pickup.timezone,
                    pickup_where,
                ),
                (
                    "dropoff",
                    f"Return car: {rental.vendor}",
                    rental.dropoff_datetime,
                    rental.dropoff.timezone,
                    dropoff_where,
                ),
            ):
                if not when:
                    continue
                at = timed(when, tz_name)
                lines += _event_header(f"{rental.id}-{suffix}", now_utc) + [
                    f"DTSTART:{at}",
                    f"DTEND:{_plus_minutes(at, 30)}",
                    f"SUMMARY:{_escape(summary)}",
                    f"LOCATION:{_escape(where)}",
                    f"DESCRIPTION:{description}",
                    "BEGIN:VALARM",
                    "TRIGGER:-PT1H",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:{_escape(f'{summary} in 1 hour')}",
                    "END:VALARM",
                    "END:VEVENT",
                ]
        return lines

    @staticmethod
    def _day_note_events(trip_id: str, day_notes, now_utc: str) -> list[str]:
        """All-day events for day-planner content.

        Planner entries have no time of their own, so they become all-day
        events rather than being pinned to an invented hour. DTEND on an
        all-day event is *exclusive* — it has to be the following day, or the
        event renders as zero-length and disappears in most clients.
        """
        lines: list[str] = []
        for row in day_notes:
            note, items = _parse_day_content(row.content)
            note = note.strip()
            texts = [str(i.get("text", "")).strip() for i in items if isinstance(i, dict)]
            texts = [t for t in texts if t]
            if not note and not texts:
                continue

            try:
                day = date.fromisoformat(row.date)
            except (ValueError, TypeError):
                continue

            # The summary is the first line of the note, falling back to the
            # first checklist item, so the calendar shows something meaningful
            # without opening the event.
            headline = note.splitlines()[0].strip() if note else texts[0]
            if len(headline) > 60:
                headline = headline[:57].rstrip() + "…"

            body: list[str] = []
            if note:
                body.append(note)
            if texts:
                if body:
                    body.append("")
                body.extend(
                    ("☑ " if item.get("checked") else "☐ ") + str(item.get("text", "")).strip()
                    for item in items
                    if isinstance(item, dict) and str(item.get("text", "")).strip()
                )

            lines += _event_header(f"{trip_id}-day-{row.date}", now_utc) + [
                f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{(day + timedelta(days=1)).strftime('%Y%m%d')}",
                f"SUMMARY:{_escape(headline)}",
                f"DESCRIPTION:{_escape(chr(10).join(body))}",
                "TRANSP:TRANSPARENT",
                "END:VEVENT",
            ]
        return lines

    def _can_access(self, trip_id: str, user_id: int) -> bool:
        from ..auth import can_access_trip
        from ..database import db_conn

        with db_conn() as conn:
            return can_access_trip(trip_id, user_id, conn)


ical_service = IcalService()
