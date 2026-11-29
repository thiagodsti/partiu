"""A stay's address in the local script, for showing a taxi driver.

Trip.com prints a China property's address twice: in English, and in Chinese on
the line under it. The English one is what `address` holds (it is what the
traveller reads, and what the geocoder is asked first); the Chinese one is what
a driver in Chengdu can read. `local_address` keeps it, filled by the Trip.com
import (and by a rescan for stays imported before) or typed in the stay form.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0046"
down_revision: str | None = "0045"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE trip_stays ADD COLUMN local_address TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE trip_stays DROP COLUMN local_address")
