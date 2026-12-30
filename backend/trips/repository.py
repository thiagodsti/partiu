"""Repository for the `trips` table and the read-heavy joins needed to enrich a
trip with flight counts, owner usernames, expense totals, Immich album links, and
the pre-normalised search index."""

import sqlite3
import uuid

from ..database import db_conn, db_write
from .destination import main_destination
from .domain import Trip
from .mappers import row_to_trip


class TripRepository:
    # -- Reads: single/bulk trips -------------------------------------------

    def list_owned(self, user_id: int) -> list[Trip]:
        with db_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM trips WHERE user_id = ? ORDER BY start_date ASC", (user_id,)
            ).fetchall()
        return [row_to_trip(r) for r in rows]

    def list_shared_accepted(self, user_id: int) -> list[Trip]:
        with db_conn() as conn:
            rows = conn.execute(
                """SELECT t.* FROM trips t
                   JOIN trip_shares ts ON ts.trip_id = t.id
                   WHERE ts.user_id = ? AND ts.status = 'accepted'
                   ORDER BY t.start_date ASC""",
                (user_id,),
            ).fetchall()
        return [row_to_trip(r) for r in rows]

    def get_by_id(self, trip_id: str) -> Trip | None:
        with db_conn() as conn:
            row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        return row_to_trip(row) if row else None

    def get_flights_for_trip(self, trip_id: str) -> list[dict]:
        """The trip's flights without the mail each came from: that is often
        100 KB or more of HTML a flight, which the trip page never shows (it
        has /api/flights/{id}/email) and every phone would download."""
        with db_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM flights WHERE trip_id = ? ORDER BY departure_datetime",
                (trip_id,),
            ).fetchall()
        return [{k: r[k] for k in r.keys() if k != "email_body"} for r in rows]

    def get_owner_username(self, user_id: int | None) -> str | None:
        if user_id is None:
            return None
        with db_conn() as conn:
            row = conn.execute(
                "SELECT username, display_name FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        # The name others see (migration 0048) when there is one.
        return (row["display_name"] or row["username"]) if row else None

    # -- Bulk "attach extras" queries for the list endpoint -------------------

    def get_flight_counts(self, trip_ids: list[str]) -> dict[str, int]:
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"SELECT trip_id, COUNT(*) AS cnt FROM flights WHERE trip_id IN ({placeholders}) GROUP BY trip_id",
                trip_ids,
            ).fetchall()
        return {r["trip_id"]: r["cnt"] for r in rows}

    def get_segment_counts(self, trip_ids: list[str]) -> dict[str, int]:
        """Ground legs per trip, for the trips-list card.

        A sibling of get_flight_counts rather than a UNION with it: the card
        names each kind separately ("2 trains", not "2 legs"), so the counts
        have to stay apart.
        """
        return self._count_by_trip("trip_segments", trip_ids)

    def get_stay_counts(self, trip_ids: list[str]) -> dict[str, int]:
        """Stays per trip, for the trips-list card."""
        return self._count_by_trip("trip_stays", trip_ids)

    def get_car_rental_counts(self, trip_ids: list[str]) -> dict[str, int]:
        """Car rentals per trip, for the trips-list card. Counted separately
        from segments for the same reason stays are: a hired car is not a leg,
        and "3 legs" on a trip whose only ground entry is a rental would be a
        count of something that never happened."""
        return self._count_by_trip("trip_car_rentals", trip_ids)

    @staticmethod
    def _count_by_trip(table: str, trip_ids: list[str]) -> dict[str, int]:
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"SELECT trip_id, COUNT(*) AS cnt FROM {table} "
                f"WHERE trip_id IN ({placeholders}) GROUP BY trip_id",
                trip_ids,
            ).fetchall()
        return {r["trip_id"]: r["cnt"] for r in rows}

    def get_people_counts(self, trip_ids: list[str]) -> dict[str, dict[str, int]]:
        """Accepted collaborators and outstanding invitations per trip.

        Kept apart from the content counts above because people are not things
        on the trip, and kept as two numbers rather than one because someone who
        has been invited has not joined: adding a pending invite to the
        collaborator count would claim a companion who may yet decline.

        The owner is deliberately **not** counted here — the caller adds them, so
        the number means the same thing whoever is looking at it. Rejected shares
        count as nothing at all; they are neither a collaborator nor an open
        invitation. Guests on the trip's roster are counted as a third figure:
        they are companions, but they are not accounts and cannot be invited.
        """
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"SELECT trip_id, status, COUNT(*) AS cnt FROM trip_shares "
                f"WHERE trip_id IN ({placeholders}) AND status IN ('accepted', 'pending') "
                f"GROUP BY trip_id, status",
                trip_ids,
            ).fetchall()
        counts: dict[str, dict[str, int]] = {}
        for r in rows:
            counts.setdefault(r["trip_id"], {"accepted": 0, "pending": 0, "guests": 0})[
                r["status"]
            ] = r["cnt"]

        # Guests are companions too, and the roster (migration 0036) is what the
        # expense pickers are bounded by — so a trip with three guests and no
        # collaborators has four people on it, not one.
        with db_conn() as conn:
            guest_rows = conn.execute(
                f"SELECT trip_id, COUNT(*) AS cnt FROM trip_guests "
                f"WHERE trip_id IN ({placeholders}) GROUP BY trip_id",
                trip_ids,
            ).fetchall()
        for r in guest_rows:
            counts.setdefault(r["trip_id"], {"accepted": 0, "pending": 0, "guests": 0})[
                "guests"
            ] = r["cnt"]
        return counts

    def get_segment_types(self, trip_ids: list[str]) -> dict[str, list[str]]:
        """The distinct transport types on each trip, so a card can say "trains"
        rather than the generic "legs" when a trip only uses one kind."""
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT trip_id, type FROM trip_segments "
                f"WHERE trip_id IN ({placeholders})",
                trip_ids,
            ).fetchall()
        out: dict[str, list[str]] = {}
        for r in rows:
            out.setdefault(r["trip_id"], []).append(r["type"])
        return {k: sorted(v) for k, v in out.items()}

    def get_usernames(self, user_ids: list[int]) -> dict[int, str]:
        if not user_ids:
            return {}
        placeholders = ",".join("?" * len(user_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"SELECT id, COALESCE(display_name, username) AS name"
                f" FROM users WHERE id IN ({placeholders})",
                user_ids,
            ).fetchall()
        # The name others see (migration 0048), else the username.
        return {r["id"]: r["name"] for r in rows}

    def get_expenses_totals(self, trip_ids: list[str]) -> dict[str, dict[str, float]]:
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"SELECT trip_id, currency, SUM(amount) AS total"
                f" FROM trip_expenses WHERE trip_id IN ({placeholders})"
                f" GROUP BY trip_id, currency",
                trip_ids,
            ).fetchall()
        totals: dict[str, dict[str, float]] = {}
        for r in rows:
            totals.setdefault(r["trip_id"], {})[r["currency"]] = r["total"]
        return totals

    def get_expenses_total(self, trip_id: str) -> dict[str, float]:
        with db_conn() as conn:
            rows = conn.execute(
                "SELECT currency, SUM(amount) AS total FROM trip_expenses"
                " WHERE trip_id = ? GROUP BY currency",
                (trip_id,),
            ).fetchall()
        return {r["currency"]: r["total"] for r in rows}

    def get_immich_album_ids(self, trip_ids: list[str], user_id: int) -> dict[str, str]:
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"SELECT trip_id, album_id FROM trip_immich_albums"
                f" WHERE trip_id IN ({placeholders}) AND user_id = ?",
                [*trip_ids, user_id],
            ).fetchall()
        return {r["trip_id"]: r["album_id"] for r in rows}

    def get_immich_album_id(self, trip_id: str, user_id: int) -> str | None:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT album_id FROM trip_immich_albums WHERE trip_id = ? AND user_id = ?",
                (trip_id, user_id),
            ).fetchone()
        return row["album_id"] if row else None

    def get_search_index_rows(self, trip_ids: list[str]) -> dict[str, sqlite3.Row]:
        """One joined/aggregated row per trip with concatenated flight fields,
        used to build the pre-normalised full-text search index."""
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    f.trip_id,
                    GROUP_CONCAT(COALESCE(f.departure_airport, ''), ' ') AS dep_iatas,
                    GROUP_CONCAT(COALESCE(f.arrival_airport,   ''), ' ') AS arr_iatas,
                    GROUP_CONCAT(COALESCE(dep.city_name,       ''), ' ') AS dep_cities,
                    GROUP_CONCAT(COALESCE(arr.city_name,       ''), ' ') AS arr_cities,
                    GROUP_CONCAT(COALESCE(dep.country_code,    ''), ' ') AS dep_countries,
                    GROUP_CONCAT(COALESCE(arr.country_code,    ''), ' ') AS arr_countries,
                    GROUP_CONCAT(COALESCE(f.airline_name,      ''), ' ') AS airlines,
                    GROUP_CONCAT(COALESCE(f.flight_number,     ''), ' ') AS flight_nums,
                    GROUP_CONCAT(COALESCE(f.booking_reference, ''), ' ') AS booking_refs
                FROM flights f
                LEFT JOIN airports dep ON dep.iata_code = f.departure_airport
                LEFT JOIN airports arr ON arr.iata_code = f.arrival_airport
                WHERE f.trip_id IN ({placeholders})
                GROUP BY f.trip_id
                """,
                trip_ids,
            ).fetchall()
        return {r["trip_id"]: r for r in rows}

    # -- Writes: trip CRUD ---------------------------------------------------

    def list_destinations(self, trip_ids: list[str]) -> dict[str, list[dict]]:
        """trip_id -> its destinations, in the order the traveller listed them."""
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"""SELECT trip_id, name, lat, lon, country_code
                    FROM trip_destinations
                    WHERE trip_id IN ({placeholders})
                    ORDER BY trip_id, sort_order, rowid""",
                trip_ids,
            ).fetchall()
        out: dict[str, list[dict]] = {}
        for row in rows:
            out.setdefault(row["trip_id"], []).append(
                {
                    "name": row["name"],
                    "lat": row["lat"],
                    "lon": row["lon"],
                    "country_code": row["country_code"],
                }
            )
        return out

    def set_destinations(self, trip_id: str, places: list[dict], now: str) -> None:
        """Replace a trip's destinations wholesale.

        Delete-then-insert rather than a diff: the list is short, it is edited as
        a whole on the form, and its *order* is part of what the user chose — a
        diff would have to renumber `sort_order` anyway.
        """
        with db_write() as conn:
            conn.execute("DELETE FROM trip_destinations WHERE trip_id = ?", (trip_id,))
            conn.executemany(
                """INSERT INTO trip_destinations
                       (id, trip_id, name, lat, lon, country_code, sort_order, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        str(uuid.uuid4()),
                        trip_id,
                        place["name"],
                        place.get("lat"),
                        place.get("lon"),
                        place.get("country_code"),
                        index,
                        now,
                    )
                    for index, place in enumerate(places)
                ],
            )

    def get_segment_booking_refs(self, trip_ids: list[str]) -> dict[str, str]:
        """trip_id -> its ground legs' booking references, space-joined.

        A bulk sibling of ``get_search_index_rows`` rather than a join inside it:
        that query is ``FROM flights``, so a rail-only trip produces no row there
        at all. Searching a booking reference has to keep working now that the
        reference is typed on the leg rather than on the trip.
        """
        if not trip_ids:
            return {}
        placeholders = ",".join("?" * len(trip_ids))
        with db_conn() as conn:
            rows = conn.execute(
                f"""SELECT trip_id,
                           GROUP_CONCAT(COALESCE(booking_reference, ''), ' ') AS refs
                    FROM trip_segments
                    WHERE trip_id IN ({placeholders})
                    GROUP BY trip_id""",
                trip_ids,
            ).fetchall()
        return {row["trip_id"]: row["refs"] or "" for row in rows}

    def create(
        self,
        trip_id: str,
        name: str,
        booking_refs_json: str,
        start_date: str,
        end_date: str,
        origin_airport: str,
        destination_airport: str,
        user_id: int,
        now: str,
        is_auto_generated: bool = False,
    ) -> None:
        with db_write() as conn:
            conn.execute(
                """INSERT INTO trips (id, name, booking_refs, start_date, end_date,
                   planned_start_date, planned_end_date,
                   origin_airport, destination_airport, is_auto_generated, user_id, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    trip_id,
                    name,
                    booking_refs_json,
                    start_date,
                    end_date,
                    # A trip created by hand declares its span; one built by
                    # auto-grouping has no declaration, only its contents.
                    start_date or None if not is_auto_generated else None,
                    end_date or None if not is_auto_generated else None,
                    origin_airport,
                    destination_airport,
                    1 if is_auto_generated else 0,
                    user_id,
                    now,
                    now,
                ),
            )

    def get_owned(self, trip_id: str, user_id: int) -> Trip | None:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)
            ).fetchone()
        return row_to_trip(row) if row else None

    def update(self, trip_id: str, user_id: int, updates: dict) -> None:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        with db_write() as conn:
            conn.execute(
                f"UPDATE trips SET {set_clause} WHERE id = ? AND user_id = ?",
                (*updates.values(), trip_id, user_id),
            )

    def delete_owned(self, trip_id: str, user_id: int) -> None:
        """Delete a trip along with its flights (boarding_passes/trip_documents
        cascade via their own foreign keys)."""
        with db_write() as conn:
            conn.execute(
                "DELETE FROM flights WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)
            )
            conn.execute("DELETE FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id))

    # -- Merge -----------------------------------------------------------------

    # Children of a trip that simply change trips on a merge, with the column
    # that orders them, if any: the source's rows go after the target's.
    _MERGE_MOVE: tuple[tuple[str, str | None], ...] = (
        ("trip_stays", None),
        ("trip_segments", None),
        ("trip_car_rentals", None),
        ("trip_documents", None),
        ("trip_expenses", None),
        ("trip_plan_stops", None),
        ("trip_plan_items", "sort_order"),
        ("trip_plan_tasks", "sort_order"),
        ("packing_items", "sort_order"),
        ("trip_destinations", "sort_order"),
    )
    # One row per trip and key: the target's row wins, the source's moves only
    # where the target has none (UPDATE OR IGNORE leaves the clashing ones).
    # Budget members follow their budget, a clashing budget's into the target's.
    _MERGE_MOVE_UNLESS_TAKEN: tuple[str, ...] = (
        # The roster: expenses that moved name these guests as payer or
        # participant. A collaborator may put their own guests on a trip
        # shared with them (guests_service.add_to_trip), so this is no grant.
        "trip_guests",
        "trip_budgets",
        "trip_budget_members",
        "trip_immich_albums",
    )
    # Who sees the trip: the source owner's to give, so shares move only into a
    # trip the same user owns. Merging into a trip someone shared with you
    # must not hand your shares access to their trip.
    _MERGE_MOVE_IF_SAME_OWNER: tuple[str, ...] = ("trip_shares",)

    def merge_trips(self, source_trip_id: str, target_trip_id: str, user_id: int, now: str) -> None:
        """Move everything on the source trip into the target, delete the source,
        then recompute the target's span, all in one transaction.

        Nothing on the source may be lost: deleting it cascades to every table
        that points at trips, so whatever is still there at the end is gone.
        Flights and every child move; where the target already has the one row a
        key allows (a day's note, a budget) the two are combined or the
        target's is kept; the note is appended, the booking references joined,
        the planned span widened. Shares move only between two trips of the
        same owner.
        """
        with db_write() as conn:
            # trip_budget_members points at trip_budgets by (trip_id, user_id)
            # with no ON UPDATE: moving either first breaks the key until the
            # other moves. Checked at commit instead, when both have.
            conn.execute("PRAGMA defer_foreign_keys = ON")
            conn.execute(
                "UPDATE flights SET trip_id = ?, updated_at = ? WHERE trip_id = ?",
                (target_trip_id, now, source_trip_id),
            )
            for table, order_col in self._MERGE_MOVE:
                if order_col:
                    conn.execute(
                        f"""UPDATE {table}
                            SET {order_col} = COALESCE({order_col}, 0) + 1 + COALESCE(
                                (SELECT MAX({order_col}) FROM {table} WHERE trip_id = ?), 0)
                            WHERE trip_id = ?""",  # noqa: S608 — fixed table names
                        (target_trip_id, source_trip_id),
                    )
                if table == "trip_expenses":
                    # client_ref is unique per trip (offline-created expenses).
                    conn.execute(
                        """UPDATE trip_expenses SET client_ref = NULL
                           WHERE trip_id = ? AND client_ref IN (
                               SELECT client_ref FROM trip_expenses
                               WHERE trip_id = ? AND client_ref IS NOT NULL)""",
                        (source_trip_id, target_trip_id),
                    )
                conn.execute(
                    f"UPDATE {table} SET trip_id = ? WHERE trip_id = ?",  # noqa: S608
                    (target_trip_id, source_trip_id),
                )

            self._merge_day_notes(conn, source_trip_id, target_trip_id, now)
            for table in self._MERGE_MOVE_UNLESS_TAKEN:
                conn.execute(
                    f"UPDATE OR IGNORE {table} SET trip_id = ? WHERE trip_id = ?",  # noqa: S608
                    (target_trip_id, source_trip_id),
                )
            owners = conn.execute(
                "SELECT id, user_id FROM trips WHERE id IN (?, ?)",
                (source_trip_id, target_trip_id),
            ).fetchall()
            owner_of = {row["id"]: row["user_id"] for row in owners}
            if owner_of.get(source_trip_id) == owner_of.get(target_trip_id):
                for table in self._MERGE_MOVE_IF_SAME_OWNER:
                    conn.execute(
                        f"UPDATE OR IGNORE {table} SET trip_id = ? WHERE trip_id = ?",  # noqa: S608
                        (target_trip_id, source_trip_id),
                    )
            # The source may have been shared with the target's owner.
            conn.execute(
                """DELETE FROM trip_shares WHERE trip_id = ?
                   AND user_id = (SELECT user_id FROM trips WHERE id = ?)""",
                (target_trip_id, target_trip_id),
            )

            self._merge_trip_fields(conn, source_trip_id, target_trip_id)
            conn.execute(
                "DELETE FROM trips WHERE id = ? AND user_id = ?", (source_trip_id, user_id)
            )
            self._recompute_span(conn, target_trip_id, now)

    @staticmethod
    def _parse_day_note(raw: str | None) -> tuple[str, list]:
        """The note text and legacy checklist of a stored day note, read the way
        frontend/src/lib/dayNotes.ts parseDayNote does (JSON object, legacy
        block array, or plain text)."""
        import json

        if not raw:
            return "", []
        try:
            parsed = json.loads(raw)
        except ValueError:
            return raw, []
        if isinstance(parsed, dict):
            items = parsed.get("items")
            return str(parsed.get("note") or ""), items if isinstance(items, list) else []
        if isinstance(parsed, list):
            blocks = [b for b in parsed if isinstance(b, dict)]
            text = next((b for b in blocks if b.get("type") == "text"), {})
            check = next((b for b in blocks if b.get("type") == "checklist"), {})
            items = check.get("items")
            return str(text.get("value") or ""), items if isinstance(items, list) else []
        return raw, []

    def _merge_day_notes(self, conn, source_trip_id: str, target_trip_id: str, now: str) -> None:
        """Day notes are one per trip and date: on a date both trips have, the
        texts and legacy checklists are combined into the target's note."""
        import json

        clashes = conn.execute(
            """SELECT t.id AS tid, t.content AS tc, s.content AS sc
               FROM trip_day_notes AS t JOIN trip_day_notes AS s ON s.date = t.date
               WHERE t.trip_id = ? AND s.trip_id = ?""",
            (target_trip_id, source_trip_id),
        ).fetchall()
        for row in clashes:
            t_note, t_items = self._parse_day_note(row["tc"])
            s_note, s_items = self._parse_day_note(row["sc"])
            if not s_note.strip() and not s_items:
                continue
            note = "\n\n".join(n for n in (t_note, s_note) if n.strip())
            conn.execute(
                "UPDATE trip_day_notes SET content = ?, updated_at = ? WHERE id = ?",
                (json.dumps({"note": note, "items": t_items + s_items}), now, row["tid"]),
            )
        conn.execute(
            "UPDATE OR IGNORE trip_day_notes SET trip_id = ? WHERE trip_id = ?",
            (target_trip_id, source_trip_id),
        )

    @staticmethod
    def _merge_trip_fields(conn, source_trip_id: str, target_trip_id: str) -> None:
        """The source's own fields that would die with its row."""
        import json

        rows = {
            r["id"]: r
            for r in conn.execute(
                """SELECT id, booking_refs, note, rating, planned_start_date, planned_end_date
                   FROM trips WHERE id IN (?, ?)""",
                (source_trip_id, target_trip_id),
            )
        }
        src, tgt = rows.get(source_trip_id), rows.get(target_trip_id)
        if src is None or tgt is None:
            return

        def refs(raw: str | None) -> list:
            try:
                value = json.loads(raw or "[]")
            except ValueError:
                return []
            return value if isinstance(value, list) else []

        booking_refs = refs(tgt["booking_refs"])
        booking_refs += [r for r in refs(src["booking_refs"]) if r not in booking_refs]
        note = "\n\n".join(n for n in (tgt["note"], src["note"]) if n and n.strip()) or None
        rating = tgt["rating"] if tgt["rating"] is not None else src["rating"]
        starts = [d for d in (tgt["planned_start_date"], src["planned_start_date"]) if d]
        ends = [d for d in (tgt["planned_end_date"], src["planned_end_date"]) if d]
        conn.execute(
            """UPDATE trips SET booking_refs = ?, note = ?, rating = ?,
                   planned_start_date = ?, planned_end_date = ?
               WHERE id = ?""",
            (
                json.dumps(booking_refs),
                note,
                rating,
                min(starts) if starts else None,
                max(ends) if ends else None,
                target_trip_id,
            ),
        )

    def recompute_span(self, trip_id: str, now: str, include_airports: bool = True) -> None:
        """Standalone version of the span recompute, for callers (e.g. the flights
        feature, after creating/updating a flight) that aren't already inside a
        trips-repository write transaction."""
        with db_write() as conn:
            self._recompute_span(conn, trip_id, now, include_airports)

    @staticmethod
    def _recompute_span(conn, trip_id: str, now: str, include_airports: bool = True) -> None:
        """Recalculate start/end dates and airports from everything now in the
        trip. start_date = earliest departure; end_date = latest arrival.

        Dates span **flights, ground segments, stays and car rentals** together:
        a trip whose
        middle days are a train leg would otherwise end on its last flight, and
        the day planner — which renders one card per day in the trip's range —
        would have no card for those days to appear in. Stays count for the same
        reason and one more: accommodation is frequently booked before any
        transport is, so a stays-only trip must still have a span. Car rentals
        count for the same two reasons — the days a car is held are days of the
        trip, and a driving holiday can be nothing but a rental — and they
        contribute their denormalised local `pickup_date` / `dropoff_date` for
        exactly the reason stays do.

        Stays contribute their pre-computed local `check_in_date` /
        `check_out_date` columns rather than `DATE(check_in_datetime)`. The
        stored instants are UTC and SQLite cannot convert zones, so a 15:00
        check-in at a property in UTC-10 would otherwise widen the span by a day
        in the wrong direction.

        Origin/destination stay flight-only. They are IATA codes used for trip
        cards and the destination photo lookup; a train station has no code to
        put there. The destination is the trip's main one
        (``trips/destination.py``): on a round trip, the place the traveller went
        rather than the final arrival, which is their own origin.

        The **declared** span (`planned_start_date` / `planned_end_date`, typed on
        the trip form) is unioned in alongside the contents. Without it the span
        of a hand-made trip collapses to its first leg's day the moment that leg
        is added, which makes it useless as the bound on a date picker — the
        return leg would already fall outside its own trip. Unioning means the
        derived span can only grow past what was declared, and the declared pair
        stays editable so it can still shrink when the traveller says so.

        MIN/MAX are the aggregate forms, not the two-argument scalar ones: the
        scalars return NULL when either side is NULL, which would blank the span
        of a trip that has flights but no segments (or the reverse).

        ``include_airports=False`` recomputes the **dates only**, for the one
        caller that has already written the ends from the flights it is
        grouping: ``grouping._create_trip_for_flights``. Grouping still needs the dates recomputed, because a trip it is assigning
        flights to may already hold an imported stay whose nights fall outside
        them — writing the flight-derived pair straight in would silently crop
        the stay out of its own trip's span.
        """
        if include_airports:
            # Python, not SQL: a round trip's destination is where the traveller
            # went, not the last arrival (see trips/destination.py).
            flights = [
                dict(r)
                for r in conn.execute(
                    """SELECT departure_airport, arrival_airport, departure_datetime,
                              arrival_datetime
                       FROM flights WHERE trip_id = ?
                       ORDER BY datetime(departure_datetime) ASC""",
                    (trip_id,),
                ).fetchall()
            ]
            origin = flights[0]["departure_airport"] if flights else None
            # On flights, not origin: a flight saved without a departure airport
            # still names where the trip goes.
            destination = main_destination(flights, origin or "") if flights else None
            conn.execute(
                "UPDATE trips SET origin_airport = ?, destination_airport = ? WHERE id = ?",
                (origin, destination, trip_id),
            )
        conn.execute(
            """UPDATE trips SET
                start_date = (
                    SELECT MIN(d) FROM (
                        SELECT DATE(departure_datetime) AS d FROM flights WHERE trip_id = ?
                        UNION ALL
                        SELECT DATE(departure_datetime) FROM trip_segments WHERE trip_id = ?
                        UNION ALL
                        SELECT check_in_date FROM trip_stays WHERE trip_id = ?
                        UNION ALL
                        SELECT pickup_date FROM trip_car_rentals WHERE trip_id = ?
                        UNION ALL
                        SELECT planned_start_date FROM trips WHERE id = ?
                    )
                ),
                end_date = (
                    SELECT MAX(d) FROM (
                        SELECT DATE(arrival_datetime) AS d FROM flights WHERE trip_id = ?
                        UNION ALL
                        SELECT DATE(arrival_datetime) FROM trip_segments WHERE trip_id = ?
                        UNION ALL
                        SELECT check_out_date FROM trip_stays WHERE trip_id = ?
                        UNION ALL
                        SELECT dropoff_date FROM trip_car_rentals WHERE trip_id = ?
                        UNION ALL
                        SELECT planned_end_date FROM trips WHERE id = ?
                    )
                ),
                updated_at = ?
            WHERE id = ?""",
            (trip_id,) * 10 + (now, trip_id),
        )

    # -- Flight assignment -----------------------------------------------------

    def trip_owned_exists(self, trip_id: str, user_id: int) -> bool:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT id FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)
            ).fetchone()
        return row is not None

    def flight_owned_exists(self, flight_id: str, user_id: int) -> bool:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT id FROM flights WHERE id = ? AND user_id = ?", (flight_id, user_id)
            ).fetchone()
        return row is not None

    def assign_flight(self, flight_id: str, trip_id: str, user_id: int, now: str) -> None:
        with db_write() as conn:
            conn.execute(
                "UPDATE flights SET trip_id = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (trip_id, now, flight_id, user_id),
            )

    def unassign_flight(self, flight_id: str, trip_id: str, user_id: int, now: str) -> None:
        with db_write() as conn:
            conn.execute(
                "UPDATE flights SET trip_id = NULL, updated_at = ? WHERE id = ? AND trip_id = ? AND user_id = ?",
                (now, flight_id, trip_id, user_id),
            )

    # -- Destination city resolution (for the image feature) ------------------

    def get_destination_airport(self, trip_id: str) -> str | None:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT destination_airport FROM trips WHERE id = ?", (trip_id,)
            ).fetchone()
        return row["destination_airport"] if row else None

    def get_last_flight_arrival_airport(self, trip_id: str) -> str | None:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT arrival_airport FROM flights WHERE trip_id = ? "
                "ORDER BY departure_datetime DESC LIMIT 1",
                (trip_id,),
            ).fetchone()
        return row["arrival_airport"] if row else None

    def get_airport_city(self, iata: str) -> str | None:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT city_name FROM airports WHERE iata_code = ?", (iata.upper(),)
            ).fetchone()
        return row["city_name"] if row and row["city_name"] else None

    # -- Trip image --------------------------------------------------------

    def set_image_fetched_at(self, trip_id: str, now: str) -> None:
        with db_write() as conn:
            conn.execute("UPDATE trips SET image_fetched_at = ? WHERE id = ?", (now, trip_id))

    # -- Immich album --------------------------------------------------------

    def get_immich_credentials(self, user_id: int) -> sqlite3.Row | None:
        with db_conn() as conn:
            return conn.execute(
                "SELECT immich_url, immich_api_key FROM users WHERE id = ?", (user_id,)
            ).fetchone()

    def save_immich_album(self, trip_id: str, user_id: int, album_id: str) -> None:
        with db_write() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO trip_immich_albums (trip_id, user_id, album_id) VALUES (?, ?, ?)",
                (trip_id, user_id, album_id),
            )

    def delete_immich_album(self, trip_id: str, user_id: int) -> None:
        with db_write() as conn:
            conn.execute(
                "DELETE FROM trip_immich_albums WHERE trip_id = ? AND user_id = ?",
                (trip_id, user_id),
            )

    # -- Rating / note (owner + shared collaborators) ---------------------

    def set_rating(self, trip_id: str, rating: float | None, now: str) -> None:
        with db_write() as conn:
            conn.execute(
                "UPDATE trips SET rating = ?, updated_at = ? WHERE id = ?", (rating, now, trip_id)
            )

    def set_note(self, trip_id: str, note: str | None, now: str) -> None:
        with db_write() as conn:
            conn.execute(
                "UPDATE trips SET note = ?, updated_at = ? WHERE id = ?", (note, now, trip_id)
            )
