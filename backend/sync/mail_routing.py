"""Route mail fetched from a shared "collector" mailbox to its users by recipient.

Off by default. An admin can mark their own IMAP mailbox as the collector: an
address on a domain they own (trips@example.com) and one per user
(ana@example.com) all forward into it, and each user's
``smtp_recipient_address`` says which address is theirs, the same field the
built-in SMTP server routes on.

When the collector syncs, a mail goes to:

- the user whose recipient address is among its recipients (To and Cc; the
  delivery headers forwarders add only when those name no address on the
  domain), if its sender is in that user's allowed senders (an empty list
  allows anyone, as in the SMTP server; the collector's own address takes any
  sender, as its mailbox always did); one account per mail, the first address
  that qualifies;
- the collector itself when it names no address on the domain at all (an
  airline writing straight to the mailbox), as before the feature existed;
- nobody when it names only addresses on the domain no user has: a mistyped
  address must not land someone's booking in another person's account.

Only the collector's mailbox is routed. Anyone else's IMAP mailbox imports into
its own account only, whatever the mail is addressed to: otherwise a user could
put bookings into another account by mailing themselves "To: trips@...".
"""

import email.utils
import logging
import re
from collections.abc import Iterable

logger = logging.getLogger(__name__)

COLLECTOR_SETTING = "mail_collector_user_id"
_ADDRESS_RE = re.compile(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+")


def collector_user_id() -> int | None:
    from ..database import get_global_setting

    raw = get_global_setting(COLLECTOR_SETTING, "")
    try:
        return int(raw) if raw else None
    except ValueError:
        return None


def set_collector(user_id: int, on: bool) -> None:
    """Make ``user_id``'s mailbox the collector, or stop it being one."""
    from ..database import db_write, set_global_setting

    if on:
        set_global_setting(COLLECTOR_SETTING, str(user_id))
        return
    # One conditional write: another admin who took the collector meanwhile
    # keeps it.
    with db_write() as conn:
        conn.execute(
            "UPDATE global_settings SET value = '' WHERE key = ? AND value = ?",
            (COLLECTOR_SETTING, str(user_id)),
        )


def normalize_address(address: str | None) -> str:
    """How an address is stored and compared: Python whitespace stripped
    (tabs too, which SQLite's trim() leaves), lower-case."""
    return (address or "").strip().lower()


def address_holders(address: str | None, exclude_user_id: int | None = None) -> list[int]:
    """The users whose recipient address is ``address`` once both are
    normalized, compared in Python so stored padding of any kind matches."""
    target = normalize_address(address)
    if not target:
        return []
    from ..database import db_conn

    with db_conn() as conn:
        rows = conn.execute(
            "SELECT id, smtp_recipient_address FROM users"
            " WHERE smtp_recipient_address IS NOT NULL AND smtp_recipient_address != ''"
        ).fetchall()
    return [
        row["id"]
        for row in rows
        if row["id"] != exclude_user_id
        and normalize_address(row["smtp_recipient_address"]) == target
    ]


def _domain(address: str | None) -> str | None:
    if not address or "@" not in address:
        return None
    return address.rsplit("@", 1)[1].strip().lower() or None


def routing_domain(collector_id: int | None = None) -> str | None:
    """The domain routed: that of the collector's own recipient address. With
    ``collector_id``, only if that user is still the collector, so a mailbox
    is never routed by the domain of another user made collector meanwhile."""
    collector = collector_user_id()
    if collector is None or (collector_id is not None and collector != collector_id):
        return None
    from ..database import db_conn

    with db_conn() as conn:
        row = conn.execute(
            "SELECT smtp_recipient_address FROM users WHERE id = ?", (collector,)
        ).fetchone()
    address = row["smtp_recipient_address"] if row else None
    return _domain(address) if is_routable_address(address) else None


def is_routable_address(address: str | None) -> bool:
    """A full address with a dotted domain: what a collector needs as its own."""
    return bool(address and _ADDRESS_RE.fullmatch(address.strip()))


def _parse_allowed(raw: str | None) -> set[str]:
    return {s.strip().lower() for s in (raw or "").split(",") if s.strip()}


_AMBIGUOUS = (-1, frozenset[str]())


def _users_on_domain(domain: str) -> dict[str, tuple[int, set[str] | frozenset[str]]]:
    """Each address on the domain and its owner. An address two users hold
    (written before the Users API checked for that) belongs to neither: mail to
    it is not imported rather than handed to whichever row came last."""
    from ..database import db_conn

    with db_conn() as conn:
        rows = conn.execute(
            """SELECT id, smtp_recipient_address, smtp_allowed_senders FROM users
               WHERE smtp_recipient_address IS NOT NULL AND smtp_recipient_address != ''"""
        ).fetchall()
    owners: dict[str, tuple[int, set[str] | frozenset[str]]] = {}
    for row in rows:
        address = normalize_address(row["smtp_recipient_address"])
        if _domain(address) != domain:
            continue
        if address in owners:
            logger.warning("Mail routing: %s belongs to more than one user, not routed", address)
            owners[address] = _AMBIGUOUS
        else:
            owners[address] = (row["id"], _parse_allowed(row["smtp_allowed_senders"]))
    return owners


def route_emails(emails: Iterable, collector_id: int) -> dict[int, list]:
    """Split the collector's mail by user id (see the module docstring)."""
    emails = list(emails)
    routed: dict[int, list] = {}
    domain = routing_domain(collector_id)
    if domain is None:
        routed[collector_id] = emails
        return routed

    users = _users_on_domain(domain)
    for msg in emails:
        # The addresses the sender typed decide; delivery headers only when
        # none of those is on the domain (a Bcc), as they may name the
        # collector's own address for a mail sent to a mistyped one.
        on_domain = [a for a in getattr(msg, "recipients", []) if _domain(a) == domain]
        if not on_domain:
            on_domain = _delivery_address(msg, domain, collector_id, users)
            if on_domain is None:
                logger.info("Mail routing: several delivery addresses on the domain, not imported")
                continue
        if not on_domain:
            routed.setdefault(collector_id, []).append(msg)
            continue

        # One account per mail: a flight's source key (message id and flight
        # number) is unique across accounts, so a second copy would import
        # nothing. The first address, in the order the sender wrote them, that
        # belongs to a user accepting this sender takes it; sharing the trip
        # gives the others access.
        sender = email.utils.parseaddr(msg.sender or "")[1].strip().lower()
        target: int | None = None
        for address in on_domain:
            user_id, allowed = users.get(address, (None, frozenset()))
            if user_id is None:
                logger.info("Mail routing: no user has %s, not imported", address)
                continue
            if user_id == _AMBIGUOUS[0]:
                continue
            # The collector's own address keeps importing everything, as its
            # mailbox always did: an airline may have been given it directly.
            if user_id != collector_id and allowed and sender not in allowed:
                logger.warning(
                    "Mail routing: %s is not an allowed sender for %s, not imported",
                    sender or "(no sender)",
                    address,
                )
                continue
            target = user_id
            break
        if target is not None:
            routed.setdefault(target, []).append(msg)
    return routed


def _delivery_address(msg, domain: str, collector_id: int, users: dict) -> list[str] | None:
    """The one address on the domain the delivery headers name, as a list
    ([] for none, None when they name several). The collector's own address is
    the hop a mail took into the mailbox when another one is there too."""
    found = [a for a in getattr(msg, "delivered_to", []) if _domain(a) == domain]
    others = [a for a in found if users.get(a, (None,))[0] != collector_id]
    if len(others) > 1:
        return None
    return others or found[:1]


def fill_user_addresses(user_id: int, email_address: str | None) -> None:
    """Give an account made or signed in through the provider its routing fields.

    Only when a collector is set, and only fields still empty: the recipient
    address becomes ``username@<domain>`` (unless another user has it) and the
    allowed senders the e-mail the provider vouches for, so a guest can forward
    bookings from their own address without anyone typing either in.
    """
    domain = routing_domain()
    if domain is None:
        return
    from ..database import db_write

    sender = (email_address or "").strip().lower()
    if "@" not in sender:
        sender = ""
    with db_write() as conn:
        row = conn.execute(
            """SELECT username, smtp_recipient_address, smtp_allowed_senders
               FROM users WHERE id = ?""",
            (user_id,),
        ).fetchone()
        if row is None:
            return
        address = f"{row['username'].strip().lower()}@{domain}"
        if not is_routable_address(address):  # a username such as "ana@elsewhere"
            address = ""
        if address and not (row["smtp_recipient_address"] or "").strip():
            taken = any(
                other["id"] != user_id
                and normalize_address(other["smtp_recipient_address"]) == address
                for other in conn.execute(
                    "SELECT id, smtp_recipient_address FROM users"
                    " WHERE smtp_recipient_address IS NOT NULL AND smtp_recipient_address != ''"
                )
            )
            if not taken:
                conn.execute(
                    "UPDATE users SET smtp_recipient_address = ? WHERE id = ?",
                    (address, user_id),
                )
        if sender and not (row["smtp_allowed_senders"] or "").strip():
            conn.execute(
                "UPDATE users SET smtp_allowed_senders = ? WHERE id = ?", (sender, user_id)
            )
