"""Mail the LLM fallback already read without finding a flight.

A mailbox sync looks back a day past the last one, and only a mail that
produced something enters `processed_emails`. A mail with a flight word that no
parser could read therefore went back to the model on every sync for a whole
day: about five minutes of CPU each time on a small home server. A row here
says the model answered for this mail under this parser version, and the sync
does not ask again; a new parser version (which rescans) asks once more.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0051"
down_revision: str | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS llm_attempts (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            email_message_id TEXT NOT NULL,
            parser_version TEXT NOT NULL,
            attempted_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (user_id, email_message_id)
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS llm_attempts")
