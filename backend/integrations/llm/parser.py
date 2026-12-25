"""
LLM-based flight extractor — optional fallback for unknown airlines.

Calls a locally running Ollama instance and asks it to extract structured
flight data from raw email text.  Completely disabled when OLLAMA_URL is
not set in the environment.

Usage (programmatic):
    from backend.integrations.llm.parser import llm_extract_flights, llm_available
    if llm_available():
        flights = llm_extract_flights(email_msg)
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any

# The airport check lives in parsers/airport_grounding (the KItinerary tier uses
# it too); re-exported under the names the eval tool and tests import.
from ...parsers.airport_grounding import (  # noqa: F401 - re-exports
    _MAX_AIRPORTS_PER_WORD,
    airport_candidates,
)
from ...parsers.airport_grounding import airport_in_text as _airport_in_text
from ...parsers.airport_grounding import airport_index as _airport_index  # noqa: F401

logger = logging.getLogger(__name__)

_PROMPT_SYSTEM = """\
Extract flight booking data from airline confirmation emails and return it as JSON.

YOUR RESPONSE MUST USE EXACTLY THIS STRUCTURE — no other field names are valid:

{"has_flight": true, "booking_reference": "ABC123", "flights": [
  {"flight_number": "SK117", "dep_airport": "ARN", "arr_airport": "CPH",
   "dep_datetime": "2025-06-10T06:15:00", "arr_datetime": null,
   "dep_date": "2025-06-10", "airline_name": "SAS", "airline_code": "SK",
   "passenger_name": "JANE SMITH", "seat": "14C", "cabin_class": "Economy"}
]}

If no flight booking: {"has_flight": false}

FIELD RULES:

has_flight: true only for confirmed bookings with a booking reference and flight \
numbers. false for marketing, loyalty updates, check-in reminders without itinerary.

flight_number: the identifier for a specific flight leg. \
Look for keywords "Voo", "Vuelo", "Flight", "Vol", "Flug", "Fly" followed by digits — \
those digits are the flight number. Also look for 3-5 digit numbers that appear \
alongside or immediately before/after a departure airport, arrival airport, or \
departure time — those are flight numbers. \
Always prefix with the airline's 2-letter IATA code: e.g. digits "1234" from an \
email by an airline whose code is "XY" → "XY1234"; find the IATA code from the \
airline name or sender domain. \
If the code already has a 2-letter prefix (e.g. "SK117"), keep it as-is. \
Remove spaces: "LH 809" → "LH809". \
Booking references (short alphanumeric codes like "TESTR5") are NOT flight numbers. \
Ticket numbers (long numeric strings, 10+ digits) are NOT flight numbers.

seat: the passenger's seat assignment — row number followed by a letter (e.g. "6C", \
"14A"). NEVER a plain number. null if not present.

dep_airport / arr_airport: exactly 3 uppercase IATA letters. Extract directly from \
the email — the code is always written explicitly. Look for patterns like \
"Frankfurt (FRA)", standalone "ARN", city then code "(FLN)", or "Partida de ARN". \
dep_airport and arr_airport must be different airports.

dep_datetime: format YYYY-MM-DDTHH:MM:SS — combine the date and time into one value. \
If the email shows "02/03 • 13:20", dep_datetime is "YYYY-03-02T13:20:00". \
arr_datetime: same format, or null. \
dep_date: format YYYY-MM-DD, or null. \
For any date shown as DD/MM without a year, derive the year from the "Email date" \
header — if the flight month is earlier than the email month, the year is +1.

airline_code: 2-letter IATA code only (e.g. SK, LH, LA, FR, AD). Never 3-letter.

passenger_name: copy exactly as written — never anonymize or replace with placeholders. \
If multiple passengers share the same booking, use the first passenger's name for every \
flight leg (repeat it on each leg — do not leave it null on any leg).

booking_reference: the PNR/confirmation code (short alphanumeric, e.g. TESTR5). \
null if not present.

CONNECTING FLIGHTS: extract each leg as a separate flight object with its own \
flight_number, dep_airport, arr_airport, and times. The stop city is the arrival \
of leg 1 and the departure of leg 2.

Return only the JSON. No explanation, no markdown.
"""

_PROMPT_USER_TEMPLATE = """\
Extract flight data from the following email. Use ONLY dates and codes that appear in the email body.

Sender: {sender}
Subject: {subject}
Email date: {today}

Email body:
{body}
"""

_IATA_RE = re.compile(r"^[A-Z]{3}$")
from ...utils import FLIGHT_NUMBER_RE as _FN_RE  # noqa: E402


def llm_available() -> bool:
    """Return True if Ollama is configured (OLLAMA_URL is set)."""
    from ...config import settings

    return bool(settings.OLLAMA_URL)


_FLIGHT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["has_flight"],
    "properties": {
        "has_flight": {"type": "boolean"},
        "booking_reference": {"type": ["string", "null"]},
        "flights": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "flight_number": {"type": ["string", "null"]},
                    "dep_airport": {"type": ["string", "null"]},
                    "arr_airport": {"type": ["string", "null"]},
                    "dep_datetime": {"type": ["string", "null"]},
                    # A string, never null: validate_flights drops every leg without
                    # an arrival time, and given the choice the model left it out
                    # of legs whose mail prints it (Ryanair, LATAM, Finnair).
                    "arr_datetime": {"type": "string"},
                    "dep_date": {"type": ["string", "null"]},
                    "airline_name": {"type": ["string", "null"]},
                    "airline_code": {"type": ["string", "null"]},
                    "passenger_name": {"type": ["string", "null"]},
                    "seat": {"type": ["string", "null"]},
                    "cabin_class": {"type": ["string", "null"]},
                },
                # Without this a small model answers {"flight_number": "AD4849"}
                # and stops: nothing in a schema obliges it to write a field it
                # merely lists, and every such leg fails validation.
                "required": [
                    "flight_number",
                    "dep_airport",
                    "arr_airport",
                    "dep_datetime",
                    "arr_datetime",
                    "dep_date",
                    "airline_code",
                ],
            },
        },
    },
}


# A four-leg itinerary is about 530 tokens of JSON and the longest answer seen
# was 1,451. Without a cap a model that loops (granite4:tiny-h once wrote
# 20,000 tokens of the same list) holds the CPU until the client timeout.
_MAX_ANSWER_TOKENS = 2048


def _call_ollama(
    prompt: str,
    model: str,
    ollama_url: str,
    timeout: int = 180,
    num_ctx: int | None = None,
) -> str | None:
    """Send a chat completion request to Ollama and return the raw response text.

    num_ctx is sent on every request: Ollama's default window (4096 tokens) is
    smaller than the system prompt plus a long itinerary, and Ollama answers 400
    to a request that does not fit rather than truncating it.
    """
    if num_ctx is None:
        from ...config import settings

        num_ctx = settings.OLLAMA_NUM_CTX
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": _PROMPT_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            # Hybrid models (qwen3.5) reason before answering unless told not
            # to: on a CPU that was 19 minutes and 6,400 tokens for one Azul
            # mail, ending in an empty answer, against 73 s without. Models
            # that do not think accept the flag and ignore it.
            "think": False,
            "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": _MAX_ANSWER_TOKENS},
            "format": _FLIGHT_SCHEMA,
        }
    ).encode()

    url = ollama_url.rstrip("/") + "/api/chat"
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
            return data.get("message", {}).get("content", "")
    except urllib.error.URLError as e:
        logger.warning("Ollama request failed: %s", e)
        return None
    except Exception as e:
        logger.warning("Ollama unexpected error: %s", e)
        return None


def _clean_flight_number(value: Any) -> str:
    """Uppercase, without spaces of either kind: the one form every check compares."""
    return str(value or "").upper().replace(" ", "").replace("\xa0", "")


def _prefix_flight_number(flight: dict[str, Any]) -> None:
    """Prefix a digits-only flight number with the airline code the model gave.

    Small models often copy "783" as printed next to a "TP" logo; the prompt asks
    for "TP783", but the code is in the same answer, so repair it here.
    """
    fn = _clean_flight_number(flight.get("flight_number"))
    code = str(flight.get("airline_code") or "").strip().upper()
    if fn.isdigit() and re.fullmatch(r"[A-Z0-9]{2}", code):
        flight["flight_number"] = code + fn


def _flight_number_in_text(flight: dict[str, Any], text: str) -> bool:
    """True when the leg's flight number appears in the mail (subject and body).

    The model is asked to copy, not to infer, and a small one invents: a Vueling
    round trip came back as "VP1234" both ways, a Norwegian reminder as "NK117".
    Both pass _validate_flight. The digits may carry leading zeros or a space
    after the airline code ("AY0806", "QR 168"), and must not be part of a longer
    number. Airports are not checked the same way: many mails print only city
    names ("Stockholm-Arlanda", "Sicily-Catania") and the model maps those to
    the right codes.
    """
    fn = _clean_flight_number(flight.get("flight_number"))
    code = fn[:2]
    digits = re.sub(r"^[A-Z0-9]{2}(?=\d)", "", fn).lstrip("0")
    if not digits.isdigit():
        return False
    if re.search(rf"(?<!\d)0*{digits}(?!\d)", text):
        return True
    # An airline code ending in a digit — GOL's G3, Avianca Brasil's O6 — puts a
    # digit right before the number ("G31234", "O66175"), which the search
    # above refuses; the whole number, code included, is what to look for then.
    return (
        re.search(rf"(?<![A-Z0-9]){re.escape(code)}\s?0*{digits}(?![A-Za-z0-9])", text) is not None
    )


def _rejection(flight: dict[str, Any], mail_text: str) -> str:
    """Why an LLM leg cannot be kept, or "" when it passes every check.

    Prefixes a digits-only flight number first. The one place these checks
    are chained, so the eval tool scores exactly what the sync would keep.
    """
    _prefix_flight_number(flight)
    if not _validate_flight(flight):
        return "failed validation"
    if not _flight_number_in_text(flight, mail_text):
        return "flight number not in the email"
    for field in ("dep_airport", "arr_airport"):
        if not _airport_in_text(flight.get(field) or "", mail_text):
            return f"{field} not named in the email"
    return ""


def _validate_flight(flight: dict[str, Any]) -> bool:
    """Basic sanity checks so we don't insert obviously wrong data."""
    dep = (flight.get("dep_airport") or "").upper()
    arr = (flight.get("arr_airport") or "").upper()
    fn = _clean_flight_number(flight.get("flight_number"))
    # All three are required
    if not dep or not arr or not fn:
        return False
    if not _IATA_RE.match(dep) or not _IATA_RE.match(arr):
        return False
    if dep == arr:
        return False
    if not _FN_RE.match(fn):
        return False
    # Must have at least a dep_date or dep_datetime
    if not flight.get("dep_datetime") and not flight.get("dep_date"):
        return False
    return True


def _normalise_flight(flight: dict[str, Any], rule_name: str, rule_code: str) -> dict[str, Any]:
    """Normalise LLM output into the schema expected by insert_flight."""
    from datetime import UTC, datetime

    dep_airport = (flight.get("dep_airport") or "").upper()
    arr_airport = (flight.get("arr_airport") or "").upper()
    fn = (
        (flight.get("flight_number") or "")
        .upper()
        .replace(" ", "")
        .replace("\xa0", "")
        .replace("-", "")
    )

    # Parse departure datetime
    dep_dt = None
    dep_raw = flight.get("dep_datetime") or flight.get("dep_date") or ""
    if dep_raw:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
            try:
                dep_dt = datetime.strptime(dep_raw[:19], fmt).replace(tzinfo=UTC)
                break
            except ValueError:
                continue

    arr_dt = None
    arr_raw = flight.get("arr_datetime") or ""
    if arr_raw:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
            try:
                arr_dt = datetime.strptime(arr_raw[:19], fmt).replace(tzinfo=UTC)
                break
            except ValueError:
                continue

    airline_name = flight.get("airline_name") or rule_name or "Unknown"
    airline_code = (flight.get("airline_code") or rule_code or "").upper()

    # Fallback: look up the code from built-in rules when the LLM left it blank
    if not airline_code and airline_name and airline_name != "Unknown":
        from ...parsers.builtin_rules import get_builtin_rules

        name_lower = airline_name.lower()
        for rule in get_builtin_rules():
            if rule.airline_code and (
                rule.airline_name.lower() in name_lower or name_lower in rule.airline_name.lower()
            ):
                airline_code = rule.airline_code
                break

    return {
        "flight_number": fn,
        "departure_airport": dep_airport,
        "arrival_airport": arr_airport,
        "departure_datetime": dep_dt,
        "arrival_datetime": arr_dt,
        "booking_reference": flight.get("booking_reference") or "",
        "passenger_name": flight.get("passenger_name") or "",
        "seat": flight.get("seat") or "",
        "cabin_class": flight.get("cabin_class") or "",
        "airline_name": airline_name,
        "airline_code": airline_code,
        "departure_terminal": "",
        "arrival_terminal": "",
        "departure_gate": "",
        "arrival_gate": "",
    }


# Lines that universally mark end-of-itinerary in airline emails — truncate here
_END_OF_CONTENT_RE = re.compile(
    r"^\s*(?:thank\s+you\s+for\s+your\s+(?:booking|purchase|order|reservation)"
    r"|best\s+regards|kind\s+regards|warm\s+regards|have\s+a\s+(?:pleasant|great|good|safe)\s+(?:journey|flight|trip)"
    r"|bon\s+voyage|boa\s+viagem|gute\s+reise"
    r"|corporate\s+headquarters|chairman\s+of\s+the\s+supervisory"
    r"|registration:\s+amtsgericht|executive\s+board:"
    # Post-itinerary service/marketing section headers
    r"|\w[\w\s]{2,30}online\s+services"  # e.g. "Lufthansa Online Services"
    r"|flight\s+services\s*$"  # standalone "Flight services" header
    r"|current\s+entry\s+regulations"
    r"|information\s+regarding\s+(?:medical|health|mask)"
    r"|baggage\s+services\s+via"
    r"|\w[\w\s]{2,20}on\s+your\s+mobile"  # e.g. "Lufthansa on your mobile"
    r"|print\s+your\s+online\s+boarding"
    r"|free\s+ejournals?"
    r"|easy\s+flight\s+data\s+transmission)\b",
    re.IGNORECASE,
)

# Individual noise lines to remove throughout the body (mid-email links, labels, legal)
_NOISE_LINE_RE = re.compile(
    r"^\s*(?:unsubscribe|terms\s+and\s+conditions|privacy\s+policy|legal\s+notice"
    r"|manage\s+(?:your\s+)?(?:email|preferences|subscription|booking)"
    r"|you\s+(?:are\s+)?(?:receiving|subscribed)"
    r"|©|\u00a9|all\s+rights\s+reserved"
    r"|this\s+(?:email|message)\s+(?:was\s+sent|is\s+(?:auto|confirm))"
    r"|if\s+you\s+(?:no\s+longer|did\s+not|wish\s+to)"
    r"|co2\s+offset|sustainable\s+aviation\s+fuel"
    r"|imprint|impressum"
    r"|do\s+not\s+reply\s+to\s+this)\b",
    re.IGNORECASE,
)


def _remove_noise_lines(text: str) -> str:
    """
    Remove individual noise lines and truncate at clear end-of-itinerary markers.
    End-of-itinerary markers (e.g. 'Best regards', 'Thank you for your booking',
    corporate boilerplate) cut everything from that point — nothing useful follows.
    """
    result = []
    for line in text.splitlines():
        if _END_OF_CONTENT_RE.match(line):
            break
        if not _NOISE_LINE_RE.match(line):
            result.append(line)
    return "\n".join(result)


_PDF_CAP = 2000  # chars per PDF attachment sent to LLM


def build_llm_body(email_msg) -> str:
    """
    Build the body text to send to the LLM.

    Uses HTML (preferred) or plain text for the email body, strips noise,
    then appends PDF attachments capped at _PDF_CAP chars each and ICS data.
    This keeps PDFs from inflating the context with legal fine print.
    """
    import re as _re

    from ...parsers.email_connector import _extract_text_from_pdf
    from ...parsers.shared import html_to_text as _html_to_text

    def _clean(text: str) -> str:
        text = _re.sub(r"=\r?\n", "", text)
        text = _re.sub(r"=([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), text)
        text = text.replace("\xa0", " ").replace("\t", " ")
        text = _re.sub(r" {2,}", " ", text)
        return _remove_noise_lines(text)

    if email_msg.html_body:
        body_text = _clean(_html_to_text(email_msg.html_body))
    else:
        body_text = _clean(email_msg.body or "")

    for pdf_bytes in getattr(email_msg, "pdf_attachments", []):
        pdf_text = _extract_text_from_pdf(pdf_bytes)[:_PDF_CAP]
        if pdf_text:
            body_text = body_text + "\n\n--- PDF ATTACHMENT ---\n" + pdf_text

    if getattr(email_msg, "ics_texts", None):
        ics_block = "--- CALENDAR ATTACHMENTS ---\n" + "\n\n".join(email_msg.ics_texts)
        body_text = body_text + "\n\n" + ics_block

    return body_text


class LlmUnreachableError(Exception):
    """Ollama is configured but did not answer (down, unreachable, timed out)."""


def _ask_model(
    email_msg, extra_context: str = "", raise_unreachable: bool = False
) -> tuple[list[dict], str]:
    """Ask the configured model about the email.

    Returns the raw flight objects it answered with (booking reference
    backfilled from the top level) and the mail text the answers must be
    checked against. ``([], "")`` when Ollama is not configured or the answer
    is unusable. ``extra_context`` is appended to the prompt (the review
    page's hints); it is never part of the checked text, so nothing in it can
    ground an answer.
    """
    from ...config import settings

    if not settings.OLLAMA_URL:
        return [], ""

    from datetime import UTC, datetime

    # The prompt derives the year of "02/03"-style dates from this, so it has to be
    # the date the email was sent, not the date of the sync.
    email_date = (email_msg.date or datetime.now(UTC)).strftime("%Y-%m-%d")

    body_text = build_llm_body(email_msg)
    # What the flight number is checked against: the mail only, not the prompt,
    # whose generated "Email date: 2026-…" line would ground an invented AD2026.
    mail_text = f"{email_msg.subject or ''}\n{body_text}"

    prompt = _PROMPT_USER_TEMPLATE.format(
        today=email_date,
        sender=email_msg.sender or "",
        subject=email_msg.subject or "",
        body=body_text,
    )
    if extra_context:
        prompt = f"{prompt}\n\n{extra_context}"

    raw = _call_ollama(
        prompt,
        settings.OLLAMA_MODEL,
        settings.OLLAMA_URL,
        timeout=settings.OLLAMA_TIMEOUT,
    )
    if raw is None and raise_unreachable:
        # The sync shrugs this off (no LLM legs this time); someone pressing a
        # button needs to hear that the model is not there, not that the email
        # holds no flight.
        raise LlmUnreachableError(settings.OLLAMA_URL)
    if not raw:
        return [], mail_text

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.debug("LLM returned non-JSON: %s", raw[:200])
        return [], mail_text

    if not data.get("has_flight"):
        return [], mail_text

    booking_ref = data.get("booking_reference") or ""
    flights = []
    for f in data.get("flights") or []:
        if not isinstance(f, dict):
            continue
        if not f.get("booking_reference") and booking_ref:
            f["booking_reference"] = booking_ref
        flights.append(f)
    return flights, mail_text


def llm_extract_flights(
    email_msg, timeout: int = 60, raise_unreachable: bool = False
) -> list[dict]:
    """
    Ask the configured Ollama model to extract flights from an email.

    Returns a list of normalised flight dicts (same schema as rule-based
    parsers), or an empty list if:
      - Ollama is not configured
      - The model says there are no flights
      - The output fails validation

    With ``raise_unreachable``, a model that does not answer raises
    LlmUnreachableError instead, so the caller can tell "no flight" from
    "ask again later".
    """
    from ..routes.check import fix_reversed_route

    raw_flights, mail_text = _ask_model(email_msg, raise_unreachable=raise_unreachable)
    results = []
    for f in raw_flights:
        reason = _rejection(f, mail_text)
        if reason:
            logger.debug("LLM flight dropped (%s): %s", reason, f)
            continue
        results.append(fix_reversed_route(_normalise_flight(f, "", "")))
    return results


def _time_in_text(value: str, text: str) -> bool:
    """The clock time of an ISO stamp ("…T13:10…") is printed in the mail,
    as "13:10", "13h10" or "1310"."""
    m = re.search(r"T(\d{2}):(\d{2})", value or "")
    if not m:
        return False
    h, mi = m.groups()
    hours = {h, h.lstrip("0") or "0"}
    return any(re.search(rf"(?<!\d){hh}[:hH.]?{mi}(?!\d)", text) for hh in hours)


# Month name prefixes per month number, in the languages of the mail Partiu reads.
_MONTH_NAMES = {
    1: ("jan",), 2: ("feb", "fev"), 3: ("mar",), 4: ("apr", "abr", "avr"),
    5: ("may", "mai", "maj", "mag"), 6: ("jun", "jui"), 7: ("jul", "jui", "lug"),
    8: ("aug", "ago", "aoû", "aou"), 9: ("sep", "set"), 10: ("oct", "out", "okt", "ott"),
    11: ("nov",), 12: ("dec", "dez", "dic", "déc"),
}  # fmt: skip


def _date_in_text(value: str, text: str) -> bool:
    """The calendar date of an ISO stamp is printed in the mail: as an ISO date,
    day-first digits ("16/11", "16.11.18") or a day beside a month name in
    either order ("16 NOV", "Nov 16", "16 de novembro")."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value or "")
    if not m:
        return False
    y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
    if f"{y}-{mo:02d}-{d:02d}" in text:
        return True
    day = rf"0?{d}"
    # A year printed beside the day and month must be this year ("16/11/2017"
    # does not confirm 2018-11-16); with no year printed, the day and month do.
    # Not followed by ":" or "h" — in "16 NOV 15:40" or "15h40" the 15 is an
    # hour, not a year.
    year = r"(?:\s*[/.\-,]?\s*(?:de\s+)?(?P<y>\d{4}|\d{2})(?![\d:hH]))?"

    def year_ok(m: re.Match) -> bool:
        printed = m.group("y")
        return not printed or printed == y or (len(printed) == 2 and printed == y[2:])

    months = "|".join(_MONTH_NAMES[mo])
    patterns = (
        rf"(?<!\d){day}[/.\-]0?{mo}(?![\d]){year}",
        rf"(?<!\d){day}(?:\s*(?:de|of)?\s*)(?:{months})[a-zçé]*\.?{year}",
        rf"\b(?:{months})[a-zçé]*\.?\s+{day}(?!\d){year}",
    )
    return any(year_ok(m) for p in patterns for m in re.finditer(p, text, re.IGNORECASE))


def llm_draft_flights(email_msg, extra_context: str = "") -> list[dict]:
    """The model's legs for a person to confirm, not for the sync to store.

    ``llm_extract_flights`` drops a leg when any field fails a check, which is
    right when nobody looks at the result. On the review page someone does, so
    a leg is kept and only the fields the email does not support are cleared:
    a flight number not printed in it, an airport it does not name, a date or
    a time it does not print, a booking code it does not contain. Each cleared field's guess is returned under ``doubts``
    ({field: guessed value}) so the page can show what the model thought
    without filling it in. Times are local wall clock ("2025-04-01T13:10").
    """
    from ..routes.check import fix_reversed_route

    raw_flights, mail_text = _ask_model(email_msg, extra_context, raise_unreachable=True)
    drafts = []
    for f in raw_flights:
        _prefix_flight_number(f)
        doubts: dict[str, str] = {}
        if not _flight_number_in_text(f, mail_text):
            doubts["flight_number"] = _clean_flight_number(f.get("flight_number"))
        leg = fix_reversed_route(_normalise_flight(f, "", ""))
        # Grounded after the route fix: it may have swapped the airports, and
        # the doubt must sit on the field that ends up holding the guess.
        for field in ("departure_airport", "arrival_airport"):
            code = (leg.get(field) or "").upper()
            if not code or not _airport_in_text(code, mail_text):
                doubts[field] = code
        times = {}
        for field in ("departure_datetime", "arrival_datetime"):
            stamp = leg.get(field)
            value = stamp.strftime("%Y-%m-%dT%H:%M") if stamp else ""
            # Both halves must be in the mail: a printed 13:20 does not make
            # the model's date a fact.
            if value and not (_time_in_text(value, mail_text) and _date_in_text(value, mail_text)):
                doubts[field] = value
                value = ""
            times[field] = value
        reference = leg.get("booking_reference") or ""
        if reference and reference.upper() not in mail_text.upper():
            doubts["booking_reference"] = reference
        draft = {
            "flight_number": leg["flight_number"],
            "departure_airport": leg["departure_airport"],
            "arrival_airport": leg["arrival_airport"],
            **times,
            "booking_reference": reference,
        }
        for field in doubts:
            draft[field] = ""
        drafts.append({**draft, "doubts": {k: v for k, v in doubts.items() if v}})
    return drafts
