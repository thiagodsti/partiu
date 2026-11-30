"""An expense's client reference, so a retried create is not a second expense.

An expense added offline waits in the page's outbox and is sent when the
connection is back; a create whose response is lost on the way (the server
committed, the phone never heard) is sent again. The client puts a random
`client_ref` on every create, and the server answers a repeat with the
expense it already made instead of writing another. Unique per trip, and
only where set: expenses from before, or from other clients, have none.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0047"
down_revision: str | None = "0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE trip_expenses ADD COLUMN client_ref TEXT")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_trip_expenses_client_ref"
        " ON trip_expenses (trip_id, client_ref) WHERE client_ref IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ux_trip_expenses_client_ref")
    op.execute("ALTER TABLE trip_expenses DROP COLUMN client_ref")
