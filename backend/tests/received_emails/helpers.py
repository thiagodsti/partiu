"""Shared set-up for the received emails tests."""

import itertools
from datetime import UTC, datetime

_n = itertools.count(1)


def make_user(address: str | None = None) -> int:
    from backend.database import db_write

    with db_write() as conn:
        return conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, smtp_recipient_address)"
            " VALUES (?, 'h', 0, ?)",
            (f"guest{next(_n)}", address),
        ).lastrowid


def mail(mid: str = "<m1@test>", subject: str = "Sua viagem", recipients=None):
    from backend.parsers.email_connector import EmailMessage

    return EmailMessage(
        message_id=mid,
        sender="Ana <ana@example.com>",
        subject=subject,
        body="",
        date=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
        recipients=recipients or [],
    )
