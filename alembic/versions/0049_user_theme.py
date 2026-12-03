"""The light/dark theme belongs to the account, like the language and accent.

NULL means "never chosen on any device yet": the page then keeps the choice
already stored in that browser and sends it up once, so nobody who had picked
light or dark loses it with this change. After that the account's value
('system', 'light' or 'dark') wins everywhere; 'system' follows the device.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0049"
down_revision: str | None = "0048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN theme TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN theme")
