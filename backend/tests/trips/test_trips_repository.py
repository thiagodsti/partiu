"""Tests for backend.trips.repository (trips CRUD + bulk enrichment queries)."""

import itertools
import uuid
from datetime import UTC, datetime

_user_counter = itertools.count(1)


def _seed_user(db_path: str) -> int:
    import sqlite3

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    username = f"testuser{next(_user_counter)}"
    conn.execute(
        "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
        (username, "hashed", 0, datetime.now(UTC).isoformat()),
    )
    conn.commit()
    user_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.close()
    return user_id


def _seed_flight(
    db_path: str,
    user_id: int,
    trip_id: str,
    dep_dt: str,
    arr_dt: str,
    dep_airport: str = "GRU",
    arr_airport: str = "LHR",
    flight_number: str = "LA800",
) -> str:
    import sqlite3

    flight_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()
    conn = sqlite3.connect(db_path)
    conn.execute(
        """INSERT INTO flights (id, user_id, trip_id, flight_number, departure_airport,
           departure_datetime, arrival_airport, arrival_datetime, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            flight_id,
            user_id,
            trip_id,
            flight_number,
            dep_airport,
            dep_dt,
            arr_airport,
            arr_dt,
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()
    return flight_id


class TestCreateAndGet:
    def test_create_and_get_by_id(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "My Trip", "[]", "2025-01-01", "2025-01-10", "GRU", "LHR", user_id, "now")

        trip = repo.get_by_id("t1")
        assert trip is not None
        assert trip.name == "My Trip"
        assert trip.user_id == user_id

    def test_get_owned_none_for_other_user(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        owner_id = _seed_user(test_db)
        other_id = _seed_user(test_db)
        repo.create("t1", "My Trip", "[]", "", "", "", "", owner_id, "now")

        assert repo.get_owned("t1", owner_id) is not None
        assert repo.get_owned("t1", other_id) is None


class TestListOwnedAndShared:
    def test_list_owned(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "Trip A", "[]", "2025-01-01", "", "", "", user_id, "now")
        assert len(repo.list_owned(user_id)) == 1

    def test_list_shared_accepted_only(self, test_db):
        import sqlite3

        from backend.trips.repository import TripRepository

        repo = TripRepository()
        owner_id = _seed_user(test_db)
        collab_id = _seed_user(test_db)
        repo.create("t1", "Shared Trip", "[]", "", "", "", "", owner_id, "now")

        conn = sqlite3.connect(test_db)
        conn.execute(
            "INSERT INTO trip_shares (trip_id, user_id, invited_by, status, created_at, updated_at)"
            " VALUES ('t1', ?, ?, 'accepted', datetime('now'), datetime('now'))",
            (collab_id, owner_id),
        )
        conn.commit()
        conn.close()

        assert len(repo.list_shared_accepted(collab_id)) == 1
        assert repo.list_shared_accepted(owner_id) == []


class TestUpdateAndDelete:
    def test_update_columns(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "Old Name", "[]", "", "", "", "", user_id, "now")

        repo.update("t1", user_id, {"name": "New Name"})
        updated = repo.get_by_id("t1")
        assert updated is not None
        assert updated.name == "New Name"

    def test_delete_owned_removes_trip_and_flights(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "Trip", "[]", "", "", "", "", user_id, "now")
        _seed_flight(test_db, user_id, "t1", "2025-01-01T10:00:00", "2025-01-01T12:00:00")

        repo.delete_owned("t1", user_id)
        assert repo.get_by_id("t1") is None
        assert repo.get_flights_for_trip("t1") == []


class TestMerge:
    def test_merge_moves_flights_deletes_source_recomputes_span(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("source", "Source", "[]", "", "", "", "", user_id, "now")
        repo.create("target", "Target", "[]", "", "", "", "", user_id, "now")
        _seed_flight(
            test_db, user_id, "source", "2025-03-01T10:00:00", "2025-03-01T12:00:00", "GRU", "LHR"
        )

        repo.merge_trips("source", "target", user_id, "2025-03-02T00:00:00")

        assert repo.get_by_id("source") is None
        target = repo.get_by_id("target")
        assert target is not None
        assert target.start_date == "2025-03-01"
        assert target.origin_airport == "GRU"
        assert target.destination_airport == "LHR"
        assert len(repo.get_flights_for_trip("target")) == 1


class TestFlightAssignment:
    def test_assign_and_unassign(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "Trip", "[]", "", "", "", "", user_id, "now")
        fid = _seed_flight(test_db, user_id, "", "2025-01-01T10:00:00", "2025-01-01T12:00:00")

        assert repo.trip_owned_exists("t1", user_id) is True
        assert repo.flight_owned_exists(fid, user_id) is True

        repo.assign_flight(fid, "t1", user_id, "now")
        assert len(repo.get_flights_for_trip("t1")) == 1

        repo.unassign_flight(fid, "t1", user_id, "now")
        assert repo.get_flights_for_trip("t1") == []


class TestBulkEnrichment:
    def test_get_flight_counts(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "Trip", "[]", "", "", "", "", user_id, "now")
        _seed_flight(test_db, user_id, "t1", "2025-01-01T10:00:00", "2025-01-01T12:00:00")
        _seed_flight(test_db, user_id, "t1", "2025-01-02T10:00:00", "2025-01-02T12:00:00")

        assert repo.get_flight_counts(["t1"]) == {"t1": 2}
        assert repo.get_flight_counts([]) == {}

    def test_get_expenses_totals(self, test_db):
        import sqlite3

        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "Trip", "[]", "", "", "", "", user_id, "now")
        conn = sqlite3.connect(test_db)
        conn.execute(
            "INSERT INTO trip_expenses (id, trip_id, description, amount, currency, created_by, created_at, updated_at)"
            " VALUES (?, 't1', 'Hotel', 100.0, 'EUR', ?, datetime('now'), datetime('now'))",
            (str(uuid.uuid4()), user_id),
        )
        conn.commit()
        conn.close()

        assert repo.get_expenses_totals(["t1"]) == {"t1": {"EUR": 100.0}}

    def test_get_search_index_rows(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "Trip", "[]", "", "", "", "", user_id, "now")
        _seed_flight(
            test_db,
            user_id,
            "t1",
            "2025-01-01T10:00:00",
            "2025-01-01T12:00:00",
            dep_airport="GRU",
            arr_airport="LHR",
            flight_number="LA800",
        )

        rows = repo.get_search_index_rows(["t1"])
        assert "t1" in rows
        assert rows["t1"]["dep_iatas"] == "GRU"
        assert rows["t1"]["flight_nums"] == "LA800"


class TestRatingAndNote:
    def test_set_rating(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "Trip", "[]", "", "", "", "", user_id, "now")
        repo.set_rating("t1", 4.5, "now")
        trip = repo.get_by_id("t1")
        assert trip is not None
        assert trip.rating == 4.5

    def test_set_note(self, test_db):
        from backend.trips.repository import TripRepository

        repo = TripRepository()
        user_id = _seed_user(test_db)
        repo.create("t1", "Trip", "[]", "", "", "", "", user_id, "now")
        repo.set_note("t1", "Great trip!", "now")
        trip = repo.get_by_id("t1")
        assert trip is not None
        assert trip.note == "Great trip!"


class TestMergeKeepsEverything:
    """Deleting the source cascades to every table that points at trips, so a
    merge must move all of it first: nothing on the source may be lost."""

    SIMPLE = (
        "trip_stays",
        "trip_segments",
        "trip_car_rentals",
        "trip_documents",
        "trip_expenses",
        "trip_plan_stops",
        "trip_plan_items",
        "trip_plan_tasks",
        "packing_items",
        "trip_destinations",
    )

    @staticmethod
    def _insert(conn, table: str, **values) -> None:
        """A row with every required column filled in generically."""
        for _cid, name, ctype, notnull, default, pk in conn.execute(f"PRAGMA table_info({table})"):
            if name in values:
                continue
            if pk and "INT" in (ctype or "").upper():
                continue
            if pk or name == "id":
                values[name] = str(uuid.uuid4())
            elif notnull and default is None:
                t = (ctype or "").upper()
                values[name] = (
                    1
                    if "INT" in t
                    else 1.0
                    if ("REAL" in t or "NUM" in t)
                    else ("2027-03-01" if "date" in name else "x")
                )
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values()))

    def test_every_child_moves_and_clashes_are_combined(self, test_db):
        import json
        import sqlite3

        from backend.trips.repository import TripRepository

        repo = TripRepository()
        owner = _seed_user(test_db)
        friend = _seed_user(test_db)
        other = _seed_user(test_db)
        repo.create("source", "Source", '["ABC123"]', "", "", "", "", owner, "now")
        repo.create("target", "Target", '["XYZ789"]', "", "", "", "", owner, "now")

        conn = sqlite3.connect(test_db)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "UPDATE trips SET note = 'target note', planned_start_date = '2027-03-05',"
            " planned_end_date = '2027-03-10' WHERE id = 'target'"
        )
        conn.execute(
            "UPDATE trips SET note = 'source note', rating = 4.5,"
            " planned_start_date = '2027-03-01', planned_end_date = '2027-03-07'"
            " WHERE id = 'source'"
        )
        for table in self.SIMPLE:
            self._insert(conn, table, trip_id="target")
            self._insert(conn, table, trip_id="source")
        # Same client_ref on both trips (unique per trip).
        conn.execute("UPDATE trip_expenses SET client_ref = 'same-ref'")
        # Day notes: one clashing date, one only on the source.
        # Stored as the frontend writes them (lib/dayNotes.ts), plus an old
        # plain-text note and a legacy checklist.
        self._insert(
            conn,
            "trip_day_notes",
            trip_id="target",
            date="2027-03-02",
            content=json.dumps({"note": "T", "items": []}),
        )
        self._insert(
            conn,
            "trip_day_notes",
            trip_id="source",
            date="2027-03-02",
            content=json.dumps({"note": "S", "items": [{"text": "visa", "checked": False}]}),
        )
        self._insert(conn, "trip_day_notes", trip_id="source", date="2027-03-03", content="S2")
        # Shares: the friend (moves), the target's own owner (dropped), a clash.
        self._insert(conn, "trip_shares", trip_id="source", user_id=friend, invited_by=owner)
        self._insert(conn, "trip_shares", trip_id="source", user_id=other, invited_by=owner)
        self._insert(conn, "trip_shares", trip_id="target", user_id=other, invited_by=owner)
        self._insert(conn, "guests", owner_id=owner, name="Ana", created_at="now")
        guest_id = conn.execute("SELECT id FROM guests").fetchone()[0]
        self._insert(conn, "trip_guests", trip_id="source", guest_id=guest_id)
        self._insert(conn, "trip_budgets", trip_id="target", user_id=owner)
        self._insert(conn, "trip_budgets", trip_id="source", user_id=owner)
        self._insert(conn, "trip_budgets", trip_id="source", user_id=friend)
        # Budget members point at their budget by (trip_id, user_id).
        self._insert(
            conn,
            "trip_budget_members",
            trip_id="source",
            owner_user_id=friend,
            member_type="user",
            member_id=owner,
        )
        self._insert(
            conn,
            "trip_budget_members",
            trip_id="source",
            owner_user_id=owner,
            member_type="user",
            member_id=friend,
        )
        self._insert(conn, "trip_immich_albums", trip_id="source", user_id=owner, album_id="a1")
        conn.commit()
        conn.close()

        repo.merge_trips("source", "target", owner, "2027-03-11T00:00:00")

        conn = sqlite3.connect(test_db)
        conn.row_factory = sqlite3.Row
        assert repo.get_by_id("source") is None
        for table in self.SIMPLE:
            n = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE trip_id = 'target'").fetchone()[0]
            assert n == 2, table
        # The source's ordered rows come after the target's.
        for table in ("trip_plan_tasks", "packing_items", "trip_destinations"):
            orders = [
                r[0]
                for r in conn.execute(
                    f"SELECT sort_order FROM {table} WHERE trip_id = 'target' ORDER BY rowid"
                )
            ]
            assert orders[1] > orders[0], table
        notes = {
            r["date"]: r["content"]
            for r in conn.execute(
                "SELECT date, content FROM trip_day_notes WHERE trip_id = 'target'"
            )
        }
        assert json.loads(notes["2027-03-02"]) == {
            "note": "T\n\nS",
            "items": [{"text": "visa", "checked": False}],
        }
        assert notes["2027-03-03"] == "S2"
        shares = {
            r[0] for r in conn.execute("SELECT user_id FROM trip_shares WHERE trip_id = 'target'")
        }
        assert shares == {friend, other}
        assert (
            conn.execute("SELECT COUNT(*) FROM trip_guests WHERE trip_id = 'target'").fetchone()[0]
            == 1
        )
        budgets = {
            r[0] for r in conn.execute("SELECT user_id FROM trip_budgets WHERE trip_id = 'target'")
        }
        assert budgets == {owner, friend}
        members = {
            tuple(r)
            for r in conn.execute(
                "SELECT owner_user_id, member_id FROM trip_budget_members WHERE trip_id = 'target'"
            )
        }
        assert members == {(friend, owner), (owner, friend)}
        assert (
            conn.execute(
                "SELECT album_id FROM trip_immich_albums WHERE trip_id = 'target'"
            ).fetchone()[0]
            == "a1"
        )
        trip = conn.execute("SELECT * FROM trips WHERE id = 'target'").fetchone()
        assert json.loads(trip["booking_refs"]) == ["XYZ789", "ABC123"]
        assert trip["note"] == "target note\n\nsource note"
        assert trip["rating"] == 4.5
        assert (trip["planned_start_date"], trip["planned_end_date"]) == (
            "2027-03-01",
            "2027-03-10",
        )

    def test_merging_into_a_trip_shared_with_you_moves_no_access(self, test_db):
        """A collaborator merging their trip into someone else's must not give
        their own shares access to it. Their guests do move: the moved expenses
        name them, and a collaborator may put their guests on a shared trip."""
        import sqlite3

        from backend.trips.repository import TripRepository

        repo = TripRepository()
        alice = _seed_user(test_db)
        bob = _seed_user(test_db)
        mallory = _seed_user(test_db)
        repo.create("source", "Alice's", "[]", "", "", "", "", alice, "now")
        repo.create("target", "Bob's", "[]", "", "", "", "", bob, "now")
        conn = sqlite3.connect(test_db)
        conn.execute("PRAGMA foreign_keys=ON")
        self._insert(conn, "trip_shares", trip_id="target", user_id=alice, invited_by=bob)
        self._insert(conn, "trip_shares", trip_id="source", user_id=mallory, invited_by=alice)
        self._insert(conn, "guests", owner_id=alice, name="Ana", created_at="now")
        guest_id = conn.execute("SELECT id FROM guests").fetchone()[0]
        self._insert(conn, "trip_guests", trip_id="source", guest_id=guest_id)
        self._insert(conn, "trip_stays", trip_id="source")
        conn.commit()
        conn.close()

        repo.merge_trips("source", "target", alice, "2027-03-11T00:00:00")

        conn = sqlite3.connect(test_db)
        shares = {
            r[0] for r in conn.execute("SELECT user_id FROM trip_shares WHERE trip_id = 'target'")
        }
        assert shares == {alice}
        assert (
            conn.execute("SELECT COUNT(*) FROM trip_guests WHERE trip_id = 'target'").fetchone()[0]
            == 1
        )
        # The content itself still moves.
        assert (
            conn.execute("SELECT COUNT(*) FROM trip_stays WHERE trip_id = 'target'").fetchone()[0]
            == 1
        )
