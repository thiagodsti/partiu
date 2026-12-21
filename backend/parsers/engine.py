"""
Flight email parsing engine.

Main entry point: extract_flights_from_email()

Flow:
  1. Try the per-airline extractor (HTML, regex, PDF — handled internally).
  2. Also try the generic PDF extractor and merge any richer fields it finds.
"""

import email
import email.policy
import logging
import re
import unicodedata
from datetime import date as date_type
from datetime import datetime
from functools import cache

from ..utils.text import fold_text
from .email_connector import EmailMessage

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Month names, from CLDR
# ---------------------------------------------------------------------------
#
# Month names come from the Unicode CLDR data that ships with Babel — wide and
# abbreviated, "format" and "stand-alone" — rather than from a hand-kept list of
# words. That list grew one language at a time, as each airline's mail turned
# up, and still missed Swedish "januari", "februari" and "mars".
#
# **Every CLDR language** (about 1,100 locales) gives its names of four letters
# or more: "stycznia", "kesäkuuta", "listopadu" — about 2,100 names, and none of
# them looks like anything else that sits between a day and a year.
#
# **Three-letter names come only from `SHORT_MONTH_LANGUAGES`**, because three
# letters is the shape of an airport code. Across all locales nearly 900 appear —
# "can", "par", "was", and codes such as "gru" (Polish December: Guarulhos) and
# "lis" (Polish November: Lisbon). `parse_flight_date` is what decides whether
# "<day> <word> <year>" is a date — the SAS block split trusts it, so "5 SK 2601"
# must not be one — and a code read as a month invents a date. Add a language
# there when its airline mail abbreviates months; its long names already work.
#
# Names are compared folded (lower case, no diacritics, Turkish dotless ı as
# i), because senders strip accents. A folded name that means different months
# in different languages ("listopad" is November in Polish and Czech, October
# in Croatian) takes the month most of them agree on, and a tie is dropped: a
# wrong month moves a booking by weeks, a missing one only fails to read it.
SHORT_MONTH_LANGUAGES = (
    "en", "pt", "es", "fr", "de", "it", "nl", "sv", "da", "nb", "nn", "fi", "tr",
)  # fmt: skip


def _mark_ranges() -> str:
    """Every Unicode combining mark, as a regex character-class body.

    `re` counts a mark as neither a letter nor part of a word, and many scripts
    write vowels as marks: Hindi "फ़रवरी" (February) is letters and marks.
    """
    import sys

    ranges: list[str] = []
    start = prev = None
    for code in range(sys.maxunicode + 1):
        if unicodedata.category(chr(code)).startswith("M"):
            if start is None:
                start = code
            elif prev is not None and code != prev + 1:
                ranges.append(_char_range(start, prev))
                start = code
            prev = code
    if start is not None and prev is not None:
        ranges.append(_char_range(start, prev))
    return "".join(ranges)


def _char_range(start: int, end: int) -> str:
    return (
        re.escape(chr(start)) if start == end else f"{re.escape(chr(start))}-{re.escape(chr(end))}"
    )


# A word in any script: a letter, then letters and combining marks. Shared with
# `shared.py`'s line patterns.
WORD = rf"[^\W\d_](?:[^\W\d_]|[{_mark_ranges()}])*"


def _is_word(key: str) -> bool:
    """Letters and marks, with inner hyphens ("quarta-feira")."""
    return bool(key) and all(
        part and all(c.isalpha() or unicodedata.category(c).startswith("M") for c in part)
        for part in key.split("-")
    )


def _month_key(name: str) -> str:
    return fold_text(name).replace("ı", "i").strip().rstrip(".")


@cache
def _month_names() -> dict[str, int]:
    """Folded month name → month number, built once from CLDR."""
    from babel import Locale, UnknownLocaleError, localedata

    votes: dict[str, dict[int, set[str]]] = {}
    for identifier in localedata.locale_identifiers():
        language = identifier.split("_")[0]
        short_ok = language in SHORT_MONTH_LANGUAGES
        try:
            months = Locale.parse(identifier).months
        except (UnknownLocaleError, ValueError):
            continue
        for context in ("format", "stand-alone"):
            for width in ("wide", "abbreviated"):
                for number, name in months[context][width].items():
                    key = _month_key(name)
                    if _is_word(key) and (len(key) >= 4 or (len(key) == 3 and short_ok)):
                        votes.setdefault(key, {}).setdefault(number, set()).add(language)

    names: dict[str, int] = {}
    for key, by_month in votes.items():
        ranked = sorted(by_month.items(), key=lambda item: len(item[1]), reverse=True)
        if len(ranked) == 1 or len(ranked[0][1]) > len(ranked[1][1]):
            names[key] = ranked[0][0]
    return names


def month_number(name: str) -> int | None:
    """The month a month name means: "mars" → 3, "Şubat" → 2, "stycznia" → 1."""
    return _month_names().get(_month_key(name))


@cache
def _weekday_names() -> frozenset[str]:
    """Folded weekday names, wide and abbreviated, in every CLDR language.

    Used only to drop a leading weekday ("qua., 23 de abr. de 2025") and only
    when the date does not read without dropping it — "mar" is Tuesday in
    Spanish and March nearly everywhere else.
    """
    from babel import Locale, UnknownLocaleError, localedata

    names: set[str] = set()
    for identifier in localedata.locale_identifiers():
        try:
            days = Locale.parse(identifier).days
        except (UnknownLocaleError, ValueError):
            continue
        for context in ("format", "stand-alone"):
            for width in ("wide", "abbreviated", "short"):
                for name in days[context][width].values():
                    key = _month_key(name)
                    if len(key) >= 2 and _is_word(key):
                        names.add(key)
    return frozenset(names)


_LEADING_WORD_RE = re.compile(rf"^({WORD}(?:-{WORD})*)\.?,?\s+")
# "16 de mar. de 2026", "16 Mar 2026", "23. Apr. 2025", "16 Mar 26". A
# two-digit year is never followed by ":" — in "16 Nov 15:40" the 15 is a clock.
_DAY_MONTH_YEAR_RE = re.compile(
    rf"(\d{{1,2}})\.?\s+(?:de\s+)?({WORD})\.?,?\s+(?:de\s+)?(\d{{4}}(?!\d)|\d{{2}}(?![\d:]))"
)
# "Mar 16, 2026"
_MONTH_DAY_YEAR_RE = re.compile(rf"({WORD})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})(?!\d)")
# "24JAN2019", "23FEV26", "23OKT2026"
_COMPACT_RE = re.compile(rf"(\d{{1,2}})({WORD})(\d{{4}}|\d{{2}})$")


def _year(raw: str) -> int:
    """A four-digit year, or a two-digit one with `strptime`'s pivot: 69-99 are
    1969-1999, 00-68 are 2000-2068."""
    if len(raw) != 2:
        return int(raw)
    return int(raw) + (1900 if int(raw) >= 69 else 2000)


def _date_or_none(year: int, month: int | None, day: int) -> date_type | None:
    if not month:
        return None
    try:
        return date_type(year, month, day)
    except ValueError:
        return None


def _parse_date_text(raw: str) -> date_type | None:
    # ISO and common numeric formats (with year)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue

    m = _DAY_MONTH_YEAR_RE.match(raw)
    if m and (d := _date_or_none(_year(m.group(3)), month_number(m.group(2)), int(m.group(1)))):
        return d

    m = _MONTH_DAY_YEAR_RE.match(raw)
    if m and (d := _date_or_none(int(m.group(3)), month_number(m.group(1)), int(m.group(2)))):
        return d

    m = _COMPACT_RE.match(raw)
    if m:
        return _date_or_none(_year(m.group(3)), month_number(m.group(2)), int(m.group(1)))
    return None


def parse_flight_date(raw: str) -> date_type | None:
    """
    Parse a date string with month and weekday names in any language CLDR
    knows (see `month_number`): "16 de mar. de 2026", "16 Mar 2026",
    "23. Apr. 2025", "2026-03-16", "Mar 16, 2026", compact "23FEV2026", and a
    leading weekday — "Wed, 23 Apr 25", "qua., 23 de abr. de 2025".
    """
    raw = raw.strip()
    parsed = _parse_date_text(raw)
    if parsed:
        return parsed
    m = _LEADING_WORD_RE.match(raw)
    if m and _month_key(m.group(1)) in _weekday_names():
        return _parse_date_text(raw[m.end() :])
    return None


def match_rule_to_email(email_msg: EmailMessage, rules):
    """
    Find the first airline rule matching the email's sender (and optionally subject).

    Also checks From:/Subject: lines embedded in forwarded message headers, so
    emails forwarded via Gmail ("---------- Forwarded message ---------") still
    match the original sender's rule.
    """
    senders = candidate_senders(email_msg)
    subjects = candidate_subjects(email_msg)

    from .builtin_rules import SUBJECT_PATTERN

    for rule in rules:
        try:
            if not any(re.search(rule.sender_pattern, s, re.IGNORECASE) for s in senders):
                continue
            if not any(re.search(SUBJECT_PATTERN, s, re.IGNORECASE) for s in subjects):
                continue
            return rule
        except re.error as e:
            logger.warning("Invalid regex in rule %s: %s", rule.airline_name, e)
    return None


# Forwarded-message header labels. Gmail (and most webmail) localises these to
# the *forwarder's* UI language, not the original sender's — a Brazilian user
# forwarding a Ryanair itinerary produces "De:", not "From:". Matching only the
# English label meant those emails reached no airline rule at all.
_FORWARDED_FROM_LABELS = r"From|De|Von|Fr[aå]n|Fra|Da|Van|Exp[eé]diteur|Remitente|L[aä]hettäjä"
_FORWARDED_SUBJECT_LABELS = r"Subject|Assunto|Asunto|Betreff|[ÄA]mne|Emne|Oggetto|Objet|Aihe"

_forwarded_from_re = re.compile(
    rf"^[ \t>]*(?:{_FORWARDED_FROM_LABELS}):[ \t]*(.*)$", re.MULTILINE | re.IGNORECASE
)
_forwarded_subject_re = re.compile(
    rf"^[ \t>]*(?:{_FORWARDED_SUBJECT_LABELS}):[ \t]*(.*)$", re.MULTILINE | re.IGNORECASE
)
# Gmail's HTML forward can wrap a header's value onto the lines below its label:
#
#   From:
#   Booking.com
#   <no-reply@cars.booking.com>
#
# A regex that requires the value on the label's line reads only "Booking.com"
# there — no domain — so the sender-gated rental reader skips the mail. Gather a
# few following lines, stopping at the next header or the forward separator.
_FORWARDED_OTHER_HEADER_RE = re.compile(
    rf"^[ \t>]*(?:{_FORWARDED_FROM_LABELS}|{_FORWARDED_SUBJECT_LABELS}|"
    r"Date|Datum|Data|To|Para|An|Cc|Cco|Bcc|Sent|Enviado|"
    r"Reply-To|Responder a|Responder para|Antwort an|Svara till|R[ée]pondre [àa]):",
    re.IGNORECASE,
)
_FORWARDED_ADDRESS_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_FORWARDED_VALUE_LINES = 3
_QUOTE_PREFIX_RE = re.compile(r"^(?:>[ ]?)+")


def _forwarded_header_values(
    body: str, pattern: re.Pattern[str], *, needs_address: bool = False
) -> list[str]:
    """Forwarded header values, whether they share the label's line or follow it.

    With ``needs_address`` (a From: line), an inline value with no address in it
    — "From: Booking.com" with "<no-reply@cars.booking.com>" on the next line —
    also gathers the lines below, since the display name alone names no sender.
    """
    lines = body[:5000].splitlines()
    values: list[str] = []
    for index, line in enumerate(lines):
        match = pattern.match(line)
        if match is None:
            continue
        inline = match.group(1).strip()
        # The lines below, up to the next header, the separator or a blank line.
        parts: list[str] = []
        ended_at_header = False
        # An indented line is a header fold (RFC 5322): certainly more value.
        folded = True
        for follow in lines[index + 1 : index + 1 + _FORWARDED_VALUE_LINES]:
            # The quote prefix ("> ", "> > ") is not indentation.
            unquoted = _QUOTE_PREFIX_RE.sub("", follow)
            stripped = unquoted.strip()
            if not stripped or stripped.startswith("---"):
                break
            if _FORWARDED_OTHER_HEADER_RE.match(follow):
                ended_at_header = True
                break
            folded = folded and unquoted[:1] in (" ", "\t")
            parts.append(stripped)
        if not inline or (needs_address and not _FORWARDED_ADDRESS_RE.search(inline)):
            # The value starts below the label (or the inline part is a bare
            # display name): the lines below are the value.
            if inline or parts:
                values.append(" ".join([inline, *parts]).strip())
        elif parts and folded:
            values.append(" ".join([inline, *parts]))
        elif parts and ended_at_header:
            # A value wrapped inside the header block ("Subject: Your car rental
            # at Lisbon" / "Airport is confirmed" / "To: …"). Only when another
            # header closes it: otherwise the next lines are the message body.
            # The one-line reading stays a candidate too: what sits between a
            # subject and the next header is not always more subject.
            values.append(inline)
            values.append(" ".join([inline, *parts]))
        else:
            values.append(inline)
    return values


def _extract_forwarded_senders(body: str) -> list[str]:
    """Extract From: addresses from forwarded-message headers in the email body."""
    values = []
    for value in _forwarded_header_values(body, _forwarded_from_re, needs_address=True):
        addresses = _FORWARDED_ADDRESS_RE.findall(value)
        values.extend(addresses or [value])
    return values


def _extract_forwarded_subjects(body: str) -> list[str]:
    """Extract Subject: lines from forwarded-message headers in the email body."""
    return _forwarded_header_values(body, _forwarded_subject_re)


def _forwarded_sources(email_msg) -> list[str]:
    """Texts that may carry an original header block.

    The rendered body is first. The raw MIME copy is read too: some forwarders
    put the quoted headers only in the text/plain part, which
    ``get_email_body_and_html`` drops when an HTML part is present.
    """
    sources = [getattr(email_msg, "body", "") or ""]
    raw = getattr(email_msg, "raw_eml", None)
    # Decoded parts before the undecoded copy, whose quoted-printable text
    # ("Caf=C3=A9") would otherwise be the first candidate read.
    if isinstance(raw, bytes):
        sources.extend(_decoded_text_parts(raw))
        sources.append(raw.decode("utf-8", errors="replace"))
    elif raw:
        sources.extend(_decoded_text_parts(str(raw).encode("utf-8", errors="replace")))
        sources.append(str(raw))
    return sources


def _decoded_text_parts(raw: bytes) -> list[str]:
    """The text/plain parts of a raw message, transfer-decoded and in their own
    charset. A forwarder that puts the quoted headers only in a base64 or
    quoted-printable text part hides them from a scan of the undecoded bytes."""
    try:
        message = email.message_from_bytes(raw, policy=email.policy.default)
    except Exception:  # noqa: BLE001 - an unreadable copy is just one source fewer
        return []
    texts: list[str] = []
    for part in message.walk():
        if part.get_content_type() != "text/plain" or part.is_attachment():
            continue
        payload = part.get_payload(decode=True)
        if not isinstance(payload, bytes):
            continue
        try:
            texts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
        except LookupError:  # a charset Python does not know
            texts.append(payload.decode("utf-8", errors="replace"))
    return texts


def _unique(values) -> list[str]:
    """Drop empty and duplicate candidates without disturbing their order."""
    return list(dict.fromkeys(v.strip() for v in values if v and v.strip()))


def candidate_senders(email_msg) -> list[str]:
    """Every sender an email could honestly be from: the envelope From plus the
    original From lines preserved in a forwarded body.

    Forwarding replaces the envelope sender with the forwarder, so a
    sender-gated reader that only looks at ``email_msg.sender`` silently skips
    the booking it was written for. Airline rules have always used this list;
    the lodging and rental readers use it too.
    """
    candidates = [getattr(email_msg, "sender", "") or ""]
    for source in _forwarded_sources(email_msg):
        candidates.extend(_extract_forwarded_senders(source))
    return _unique(candidates)


def candidate_subjects(email_msg) -> list[str]:
    """The same idea for subjects: the outer Fwd: line and the original one."""
    candidates = [getattr(email_msg, "subject", "") or ""]
    for source in _forwarded_sources(email_msg):
        candidates.extend(_extract_forwarded_subjects(source))
    return _unique(candidates)


def extract_flights_from_email(email_msg: EmailMessage, rule) -> list[dict]:
    """
    Extract flight data from an email that has been matched to an airline rule.

    Calls ``rule.extractor(email_msg, rule)`` — the per-airline unified callable
    set by ``get_builtin_rules()``.  PDF attachments are the individual rule's
    business (via ``gds_eticket`` for receipts, or its own reader): the generic
    PDF pattern that used to be merged in here contributed nothing across the
    whole email corpus while remaining able to invent a leg from any table that
    happened to look like an itinerary.
    """
    extractor = getattr(rule, "extractor", None)
    if extractor is None:
        return []

    try:
        return extractor(email_msg, rule)
    except Exception:
        logger.debug(
            "Extractor for '%s' raised an exception",
            rule.airline_name,
            exc_info=True,
        )
        return []


def merge_flights(primary: list[dict], secondary: list[dict]) -> list[dict]:
    """
    Merge ``secondary`` results into ``primary`` by filling empty fields.

    Matches flights by (flight_number, departure_airport, arrival_airport).
    Flights in ``secondary`` that have no match in ``primary`` are appended.
    """
    if not primary:
        return secondary
    if not secondary:
        return primary

    def _key(f: dict):
        return (
            f.get("flight_number", "").replace(" ", ""),
            f.get("departure_airport", ""),
            f.get("arrival_airport", ""),
        )

    primary_map = {_key(f): f for f in primary}
    for sec in secondary:
        k = _key(sec)
        if k in primary_map:
            pri = primary_map[k]
            for field_name, val in sec.items():
                if val and not pri.get(field_name):
                    pri[field_name] = val
        else:
            primary.append(sec)

    return primary
