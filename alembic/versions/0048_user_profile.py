"""A profile: the name others see, and a photo.

`display_name` is optional — without it people keep seeing the username.
The photo lives in its own table, already reduced to a small square WebP
(a few kilobytes), so it rides along in the database and its backups instead
of being one more folder to copy; `updated_at` doubles as the version the
page puts in the image URL, so a new photo is never served from a cache.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0048"
down_revision: str | None = "0047"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN display_name TEXT")
    op.execute(
        """CREATE TABLE IF NOT EXISTS user_avatars (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            image BLOB NOT NULL,
            updated_at TEXT NOT NULL
        )"""
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_avatars")
    op.execute("ALTER TABLE users DROP COLUMN display_name")
