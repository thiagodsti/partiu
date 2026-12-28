"""What happened to each mail a person sent to their Partiu address.

A guest forwards a booking to their address and then sees nothing: either the
sync has not run yet, or the mail produced no trip, and until now the app never
said which. One row per mail and user records the outcome of its latest
reading (imported, offered for review, nothing found, error) and, when nothing
was found, why — so the trips list can say "this mail had no arrival time,
forward the purchase confirmation instead".

Removing one from the list sets ``dismissed``: the row stays, so the next
sync's one-day re-read does not bring the explanation back.

Only subject, sender and dates are kept, never the body. Rows older than 90
days are pruned as new ones are written.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0052"
down_revision: str | None = "0051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS received_emails (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            message_id TEXT NOT NULL,
            subject TEXT,
            sender TEXT,
            email_date TEXT,
            received_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            outcome TEXT NOT NULL,
            reason TEXT,
            detail TEXT,
            trip_id TEXT,
            seen INTEGER NOT NULL DEFAULT 0,
            dismissed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, message_id)
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_received_emails_user_time "
        "ON received_emails (user_id, received_at)"
    )
    # The retention sweep deletes old rows for every user at once.
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_received_emails_time ON received_emails (received_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS received_emails")
