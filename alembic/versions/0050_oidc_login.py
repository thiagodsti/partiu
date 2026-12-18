"""Sign-in through an OpenID Connect provider (backend/auth/oidc.py).

`users.oidc_subject` is the provider's stable id for the person (the `sub`
claim) once an account is linked to it; unique, so one identity never opens
two accounts. `oidc_logins` holds a sign-in between leaving for the provider
and coming back: the PKCE verifier, what the flow is for, and — for the
installed app, whose provider window has cookies of its own — the identity
waiting to be picked up. Rows live for minutes and are deleted when used.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0050"
down_revision: str | None = "0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN oidc_subject TEXT")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_oidc_subject "
        "ON users(oidc_subject) WHERE oidc_subject IS NOT NULL"
    )
    op.execute("""
        CREATE TABLE IF NOT EXISTS oidc_logins (
            state TEXT PRIMARY KEY,
            code_verifier TEXT NOT NULL,
            purpose TEXT NOT NULL,
            link_user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            handoff INTEGER NOT NULL DEFAULT 0,
            confirm_code TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            subject TEXT,
            preferred_username TEXT,
            error TEXT,
            created_at TEXT NOT NULL
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS oidc_logins")
    op.execute("DROP INDEX IF EXISTS idx_users_oidc_subject")
    op.execute("ALTER TABLE users DROP COLUMN oidc_subject")
