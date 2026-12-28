"""ReceivedEmailService: what happened to each mail a person sent in.

The sync builds an ``Outcome`` per mail and hands it here. The reasons are
codes, not sentences: the frontend says them in the reader's language.

``reason`` when nothing was imported:

* ``incomplete_legs`` — a reader found legs, but the plausibility gate dropped
  every one (``detail`` names them and what was missing). The usual case is an
  airline's reminder ("important information about your trip") that prints the
  departure but not the arrival.
* ``airline_no_itinerary`` — the airline was recognised (``detail`` names it)
  but its mail holds no complete itinerary: a check-in reminder, a newsletter,
  a payment receipt.
* ``no_booking`` — nothing in it looked like a booking Partiu can read.
"""

import logging
from dataclasses import dataclass, field

from ..utils import dt_to_iso
from .repository import ReceivedEmailRepository

logger = logging.getLogger(__name__)

_LIST_LIMIT = 50


@dataclass
class Outcome:
    """What one reading of one mail produced, filled in as the sync goes."""

    flights: list[str] = field(default_factory=list)  # "LA4519 FLN→GRU"
    new_flight_ids: list[str] = field(default_factory=list)
    updates: int = 0  # flights updated, enriched, cancelled, rescheduled
    stays: int = 0
    rentals: int = 0
    others: int = 0  # KDE ground legs and planner bookings
    dropped: list[str] = field(default_factory=list)  # "LA4519 FLN→ARN: missing ..."
    airline: str | None = None
    review: bool = False
    error: bool = False
    already: bool = False  # skipped: an earlier sync imported it

    @property
    def produced(self) -> bool:
        return bool(self.flights or self.updates or self.stays or self.rentals or self.others)

    def summary(self) -> tuple[str, str | None, str | None]:
        """(outcome, reason, detail) as stored."""
        if self.error:
            return "error", None, None
        if self.produced:
            parts = list(self.flights)
            if self.stays:
                parts.append(f"stays:{self.stays}")
            if self.rentals:
                parts.append(f"rentals:{self.rentals}")
            if self.updates and not self.flights:
                parts.append(f"updates:{self.updates}")
            if self.others:
                parts.append(f"others:{self.others}")
            return "imported", None, ", ".join(parts) or None
        if self.dropped:
            reason, detail = "incomplete_legs", "; ".join(self.dropped)
        elif self.airline:
            reason, detail = "airline_no_itinerary", self.airline
        else:
            reason, detail = "no_booking", None
        return ("review" if self.review else "nothing"), reason, detail


class ReceivedEmailService:
    def __init__(self, repository: ReceivedEmailRepository | None = None) -> None:
        self._repository = repository or ReceivedEmailRepository()

    def record(self, email_msg, user_id: int, outcome: Outcome) -> None:
        """Store the outcome of one reading. Never raises: the list is a
        courtesy, it must not stop a sync."""
        if not email_msg.message_id or outcome.already:
            return
        status, reason, detail = outcome.summary()
        try:
            self._repository.record(
                user_id,
                email_msg.message_id,
                subject=(email_msg.subject or "")[:200] or None,
                sender=(email_msg.sender or "")[:200] or None,
                email_date=dt_to_iso(email_msg.date) if email_msg.date else None,
                outcome=status,
                reason=reason,
                detail=(detail or "")[:500] or None,
                trip_id=_trip_of(outcome.new_flight_ids),
            )
        except Exception as e:  # noqa: BLE001
            logger.error("User %d: could not record received email: %s", user_id, e)

    def list_recent(self, user_id: int) -> list[dict]:
        items = self._repository.list_recent(user_id, _LIST_LIMIT)
        for item in items:
            item["seen"] = bool(item["seen"])
        return items

    def count_unseen_problems(self, user_id: int) -> int:
        return self._repository.count_unseen_problems(user_id)

    def mark_seen(self, user_id: int, message_ids: list[str]) -> None:
        self._repository.mark_seen(user_id, message_ids)

    def dismiss(self, user_id: int, message_ids: list[str]) -> int:
        """Remove these mails' explanations from the list. Returns how many
        were removed."""
        return self._repository.dismiss(user_id, message_ids)

    def forward_address(self, user: dict) -> str | None:
        """The address this user can forward bookings to, when one works:
        mail routing is on and the address is on its domain, or the built-in
        SMTP server is on. None otherwise (the welcome then says nothing about
        forwarding)."""
        from ..database import get_global_setting
        from ..sync.mail_routing import normalize_address, routing_domain

        address = normalize_address(user.get("smtp_recipient_address"))
        if not address or "@" not in address:
            return None
        domain = routing_domain()
        if domain and address.endswith("@" + domain):
            return address
        if get_global_setting("smtp_server_enabled", "false") == "true":
            return address
        return None


def _trip_of(flight_ids: list[str]) -> str | None:
    if not flight_ids:
        return None
    from ..database import db_conn

    with db_conn() as conn:
        row = conn.execute(
            "SELECT trip_id FROM flights WHERE id = ? AND trip_id IS NOT NULL",
            (flight_ids[0],),
        ).fetchone()
    return row["trip_id"] if row else None


received_email_service = ReceivedEmailService()
