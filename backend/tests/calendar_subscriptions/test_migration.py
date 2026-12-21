from alembic import command
from backend.database import _get_alembic_config, db_conn, db_write


class TestMigration:
    def test_upgrade_preserves_existing_data_and_downgrade_removes_table(self, test_db):
        config = _get_alembic_config()
        command.downgrade(config, "0052")
        with db_write() as conn:
            conn.execute(
                "INSERT INTO users (id, username, password_hash, created_at) VALUES (1, 'existing', 'x', '2026-01-01')"
            )
            conn.execute(
                "INSERT INTO received_emails (user_id, message_id, received_at, updated_at, outcome) "
                "VALUES (1, 'existing-mail', '2026-01-01', '2026-01-01', 'nothing')"
            )
        command.upgrade(config, "0053")
        with db_conn() as conn:
            assert conn.execute("SELECT username FROM users WHERE id=1").fetchone()[0] == "existing"
            assert (
                conn.execute(
                    "SELECT message_id FROM received_emails WHERE user_id=1"
                ).fetchone()[0]
                == "existing-mail"
            )
            assert conn.execute("SELECT count(*) FROM calendar_subscriptions").fetchone()[0] == 0
        command.downgrade(config, "0052")
        with db_conn() as conn:
            assert (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='calendar_subscriptions'"
                ).fetchone()
                is None
            )
            assert (
                conn.execute(
                    "SELECT message_id FROM received_emails WHERE user_id=1"
                ).fetchone()[0]
                == "existing-mail"
            )
        command.upgrade(config, "head")
