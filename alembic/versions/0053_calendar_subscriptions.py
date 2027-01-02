"""Persistent calendar feed credentials."""

from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE calendar_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            scope TEXT NOT NULL CHECK(scope IN ('all', 'owned', 'shared', 'trip')),
            trip_id TEXT,
            event_filters TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK ((scope = 'trip' AND trip_id IS NOT NULL) OR
                   (scope <> 'trip' AND trip_id IS NULL))
        )
    """)
    op.execute("CREATE INDEX ix_calendar_subscriptions_user_id ON calendar_subscriptions(user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE calendar_subscriptions")
