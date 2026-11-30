"""The profile's rows: `users.display_name` and `user_avatars`."""

from datetime import UTC, datetime

from ..database import db_conn, db_write


class ProfileRepository:
    def set_display_name(self, user_id: int, name: str | None) -> None:
        with db_write() as conn:
            conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (name, user_id))

    def save_avatar(self, user_id: int, image: bytes) -> str:
        version = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
        with db_write() as conn:
            conn.execute(
                """INSERT INTO user_avatars (user_id, image, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET image = excluded.image,
                                                      updated_at = excluded.updated_at""",
                (user_id, image, version),
            )
        return version

    def delete_avatar(self, user_id: int) -> None:
        with db_write() as conn:
            conn.execute("DELETE FROM user_avatars WHERE user_id = ?", (user_id,))

    def get_avatar(self, user_id: int) -> tuple[bytes, str] | None:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT image, updated_at FROM user_avatars WHERE user_id = ?", (user_id,)
            ).fetchone()
        return (bytes(row["image"]), row["updated_at"]) if row else None

    def share_a_trip(self, viewer_id: int, user_id: int) -> bool:
        """True when the two are on at least one trip together — as owner or
        accepted collaborator, either way round. Pending invitations count
        too: the invitation shows who is asking."""
        with db_conn() as conn:
            row = conn.execute(
                """WITH members(trip_id, user_id) AS (
                       SELECT id, user_id FROM trips WHERE user_id IS NOT NULL
                       UNION
                       SELECT trip_id, user_id FROM trip_shares
                        WHERE status IN ('accepted', 'pending')
                   )
                   SELECT 1 FROM members a JOIN members b ON a.trip_id = b.trip_id
                    WHERE a.user_id = ? AND b.user_id = ? LIMIT 1""",
                (viewer_id, user_id),
            ).fetchone()
        return row is not None


profile_repository = ProfileRepository()
