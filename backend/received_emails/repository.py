"""ReceivedEmailRepository: the `received_emails` table."""

from datetime import UTC, datetime, timedelta

from ..database import db_conn, db_write
from ..utils import now_iso

KEEP_DAYS = 90


class ReceivedEmailRepository:
    def record(
        self,
        user_id: int,
        message_id: str,
        *,
        subject: str | None,
        sender: str | None,
        email_date: str | None,
        outcome: str,
        reason: str | None,
        detail: str | None,
        trip_id: str | None,
    ) -> None:
        """Insert the mail, or update its outcome when it was read again (a
        mailbox sync re-reads a day of mail). A mail already recorded as
        imported stays imported: a re-read that skips it as already processed
        produces nothing, and that is not news. A changed outcome is shown
        again (seen reset)."""
        now = now_iso()
        cutoff = (datetime.now(UTC) - timedelta(days=KEEP_DAYS)).isoformat()
        with db_write() as conn:
            conn.execute(
                """INSERT INTO received_emails
                       (user_id, message_id, subject, sender, email_date, received_at,
                        updated_at, outcome, reason, detail, trip_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (user_id, message_id) DO UPDATE SET
                       updated_at = excluded.updated_at,
                       seen = CASE WHEN received_emails.outcome = excluded.outcome
                                   THEN received_emails.seen ELSE 0 END,
                       outcome = excluded.outcome,
                       reason = excluded.reason,
                       detail = excluded.detail,
                       trip_id = COALESCE(excluded.trip_id, received_emails.trip_id)
                   WHERE received_emails.outcome != 'imported'""",
                (
                    user_id,
                    message_id,
                    subject,
                    sender,
                    email_date,
                    now,
                    now,
                    outcome,
                    reason,
                    detail,
                    trip_id,
                ),
            )
            conn.execute(
                "DELETE FROM received_emails WHERE user_id = ? AND received_at < ?",
                (user_id, cutoff),
            )

    def list_recent(self, user_id: int, limit: int) -> list[dict]:
        with db_conn() as conn:
            rows = conn.execute(
                """SELECT r.message_id, r.subject, r.sender, r.email_date, r.received_at,
                          r.outcome, r.reason, r.detail, r.seen,
                          CASE WHEN t.id IS NULL THEN NULL ELSE r.trip_id END AS trip_id,
                          t.name AS trip_name
                   FROM received_emails r
                   LEFT JOIN trips t ON t.id = r.trip_id
                   WHERE r.user_id = ? AND r.dismissed = 0
                   ORDER BY r.received_at DESC, r.rowid DESC
                   LIMIT ?""",
                (user_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_unseen_problems(self, user_id: int) -> int:
        """Mail that produced nothing or failed, not yet looked at. Mail on the
        review list is left out: it has its own line on the trips list."""
        with db_conn() as conn:
            row = conn.execute(
                """SELECT COUNT(*) FROM received_emails
                   WHERE user_id = ? AND seen = 0 AND dismissed = 0
                     AND outcome IN ('nothing', 'error')""",
                (user_id,),
            ).fetchone()
        return int(row[0])

    def dismiss(self, user_id: int, message_id: str | None) -> int:
        """Take one mail (or, with None, all of them) off the list for good:
        the row stays so a re-read does not bring it back."""
        sql = (
            "UPDATE received_emails SET dismissed = 1, seen = 1 WHERE user_id = ? AND dismissed = 0"
        )
        args: tuple = (user_id,)
        if message_id is not None:
            sql += " AND message_id = ?"
            args = (user_id, message_id)
        with db_write() as conn:
            return conn.execute(sql, args).rowcount

    def mark_all_seen(self, user_id: int) -> None:
        with db_write() as conn:
            conn.execute(
                "UPDATE received_emails SET seen = 1 WHERE user_id = ? AND seen = 0",
                (user_id,),
            )
