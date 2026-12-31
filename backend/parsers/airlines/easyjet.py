"""Parser for easyJet booking confirmation emails."""

import re

from ..engine import parse_flight_date
from ..shared import (
    _build_datetime,
    extract_booking_reference,
    get_email_text,
    is_valid_iata,
    make_flight_dict,
    resolve_iata,
)

_SECTION_RE = re.compile(
    r"(?:Informazioni\s+sui\s+passeggeri\s+e\s+sul\s+volo\s+\d+\s+di\s+\d+"
    r"|^[ \t]*Passenger\s*&\s*Flight\s+details\s+\d+\s+of\s+\d+)",
    re.IGNORECASE | re.MULTILINE,
)
_ROUTE_RE = re.compile(
    r"^[ \t]*Da[ \t]+(.+?)[ \t]+a[ \t]+(.+?)[ \t]*$", re.IGNORECASE | re.MULTILINE
)
_EN_ROUTE_RE = re.compile(
    r"^(.+?)[ \t]+to[ \t]+(.+?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_FLIGHT_RE = re.compile(r"\b(EJU|EC|EZY|U2|EZS|DS)\s*(\d{3,5})\b", re.IGNORECASE)
_CARRIER_CODES = {"EJU": "EC", "EC": "EC", "EZY": "U2", "U2": "U2", "EZS": "DS", "DS": "DS"}
_DATE_TIME = (
    r"(?:[\wÀ-ÿ.]+[, ]+)?(?P<date>\d{1,2}\s+[\wÀ-ÿ.]+\s+\d{4})"
    r"\s*[,;]?\s*(?P<time>\d{1,2}:\d{2})"
)
_DEPARTURE_RE = re.compile(
    r"^[ \t]*(?:Partenza|Departs):[ \t]*(?:\r?\n[ \t]*)?" + _DATE_TIME,
    re.IGNORECASE | re.MULTILINE,
)
_ARRIVAL_RE = re.compile(
    r"^[ \t]*(?:Arrivo|Arrives):[ \t]*(?:\r?\n[ \t]*)?" + _DATE_TIME,
    re.IGNORECASE | re.MULTILINE,
)
_GREETING_REF_RE = re.compile(
    r"\becco\s+i\s+dettagli\s+della\s+tua\s+prenotazione\s+([A-Z0-9]{6,8})\b",
    re.IGNORECASE,
)
_SUBJECT_REF_RE = re.compile(r"\bprenotazione\b[^:\r\n]{0,40}:\s*([A-Z0-9]{6,8})\b", re.IGNORECASE)
_PASSENGER_RE = re.compile(
    r"^(?:Sig\.(?:ra|na)?|Mr|Mrs|Ms|Miss|Master)\.?\s+(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def _build_labeled_datetime(match: re.Match[str] | None):
    """Build a local datetime only when a label has its own date and time."""
    if not match:
        return None
    date = parse_flight_date(match.group("date"))
    return _build_datetime(date, match.group("time")) if date else None


def _resolve_airport(name: str) -> str:
    """Use a printed IATA code when present, then fall back to city resolution."""
    code = re.search(r"\(([A-Z]{3})\)\s*$", name)
    if code and is_valid_iata(code.group(1)):
        return code.group(1)
    return resolve_iata(name)


def extract(email_msg, rule) -> list[dict]:
    """Extract each explicitly listed leg from an easyJet confirmation."""
    text = get_email_text(email_msg)
    booking_ref = extract_booking_reference(text, email_msg.subject)
    if not booking_ref:
        ref_match = _SUBJECT_REF_RE.search(email_msg.subject) or _GREETING_REF_RE.search(text)
        booking_ref = ref_match.group(1).upper() if ref_match else ""

    flights = []
    for section in _SECTION_RE.split(text)[1:]:
        # English routes are the first line after their template header and
        # are scoped to that block; Italian routes retain their explicit label.
        section = section.lstrip()
        route_match = _EN_ROUTE_RE.match(section) or _ROUTE_RE.search(section)
        if not route_match:
            continue

        # Map easyJet's three operating brands to their IATA codes per section.
        flight_match = _FLIGHT_RE.search(section[route_match.end() : route_match.end() + 180])
        if not flight_match:
            continue
        airline_code = _CARRIER_CODES[flight_match.group(1).upper()]
        flight_number = f"{airline_code}{flight_match.group(2)}"

        dep_dt = _build_labeled_datetime(_DEPARTURE_RE.search(section))
        arr_dt = _build_labeled_datetime(_ARRIVAL_RE.search(section))
        if not dep_dt or not arr_dt:
            continue

        passenger_area = section[route_match.end() :]
        seat_change = re.search(r"Cambia\s+i\s+posti", passenger_area, re.IGNORECASE)
        if seat_change:
            passenger_area = passenger_area[: seat_change.start()]
        passenger_match = _PASSENGER_RE.search(passenger_area)
        passenger = passenger_match.group(1).strip() if passenger_match else ""

        flight = make_flight_dict(
            rule,
            flight_number,
            _resolve_airport(route_match.group(1)),
            _resolve_airport(route_match.group(2)),
            dep_dt,
            arr_dt,
            booking_ref=booking_ref,
            passenger=passenger,
        )
        if flight:
            flight["airline_code"] = airline_code
            flights.append(flight)
    return flights
