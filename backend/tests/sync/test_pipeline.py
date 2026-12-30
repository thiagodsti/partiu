"""Tests for backend.sync.pipeline utility functions."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest


def _make_email_msg(message_id="<test@example.com>", subject="Test", body="", html_body=""):
    from backend.parsers.email_connector import EmailMessage

    return EmailMessage(
        message_id=message_id,
        sender="airline@example.com",
        subject=subject,
        body=body,
        date=datetime.now(UTC),
        html_body=html_body,
        pdf_attachments=[],
    )


class TestDtToIso:
    def test_none_returns_none(self):
        from backend.utils import dt_to_iso

        assert dt_to_iso(None) is None

    def test_aware_datetime(self):
        from backend.utils import dt_to_iso

        dt = datetime(2025, 6, 1, 10, 0, 0, tzinfo=UTC)
        result = dt_to_iso(dt)
        assert "2025-06-01" in result
        assert "+" in result or "Z" in result or "UTC" in result

    def test_naive_datetime_gets_utc(self):
        from backend.utils import dt_to_iso

        dt = datetime(2025, 6, 1, 10, 0, 0)
        result = dt_to_iso(dt)
        assert "2025-06-01" in result


class TestSyncState:
    """_get_sync_state/_upsert_sync_state now live as SyncRepository methods
    (see test_sync_repository.py) — these tests cover the thin pipeline
    wrappers _set_sync_status/_set_sync_complete built on top of them."""

    def test_set_and_get_sync_status(self, test_db):
        from backend.database import db_write
        from backend.sync.pipeline import _set_sync_status
        from backend.sync.repository import SyncRepository

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('u1', 'h', 1)"
            )
            user_id = cur.lastrowid

        _set_sync_status(user_id, "syncing")
        state = SyncRepository().get_latest_state(user_id)
        assert state is not None
        assert state.status == "syncing"

    def test_set_sync_status_updates_existing(self, test_db):
        from backend.database import db_write
        from backend.sync.pipeline import _set_sync_status
        from backend.sync.repository import SyncRepository

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('u2', 'h', 1)"
            )
            user_id = cur.lastrowid

        _set_sync_status(user_id, "syncing")
        _set_sync_status(user_id, "idle", error="")
        state = SyncRepository().get_latest_state(user_id)
        assert state is not None
        assert state.status == "idle"

    def test_set_sync_complete(self, test_db):
        from backend.database import db_write
        from backend.sync.pipeline import _set_sync_complete
        from backend.sync.repository import SyncRepository

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('u3', 'h', 1)"
            )
            user_id = cur.lastrowid

        now_iso = datetime.now(UTC).isoformat()
        _set_sync_complete(user_id, now_iso)
        state = SyncRepository().get_latest_state(user_id)
        assert state is not None
        assert state.status == "idle"
        assert state.last_synced_at == now_iso

    def test_set_sync_complete_updates_existing(self, test_db):
        from backend.database import db_write
        from backend.sync.pipeline import _set_sync_complete, _set_sync_status
        from backend.sync.repository import SyncRepository

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('u4', 'h', 1)"
            )
            user_id = cur.lastrowid

        _set_sync_status(user_id, "syncing")
        now_iso = datetime.now(UTC).isoformat()
        _set_sync_complete(user_id, now_iso)
        state = SyncRepository().get_latest_state(user_id)
        assert state is not None
        assert state.status == "idle"


class TestSyncedFlightFields:
    def test_builds_dedup_key_and_computed_fields(self, test_db):
        from backend.sync.pipeline import _synced_flight_fields

        email_msg = _make_email_msg(message_id="<unique-msg-id@test.com>")
        flight_data = {
            "flight_number": "LA8094",
            "departure_airport": "GRU",
            "departure_datetime": datetime(2025, 6, 1, 10, 0, 0, tzinfo=UTC),
            "arrival_airport": "LHR",
            "arrival_datetime": datetime(2025, 6, 1, 22, 0, 0, tzinfo=UTC),
        }

        fields = _synced_flight_fields(flight_data, email_msg)
        assert fields["email_message_id"] == "<unique-msg-id@test.com>:LA8094"
        assert fields["duration_minutes"] == 720


class TestInsertSyncedFlight:
    def test_insert_new_flight(self, test_db):
        from backend.database import db_conn, db_write
        from backend.sync.pipeline import _insert_synced_flight

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('u', 'h', 1)"
            )
            user_id = cur.lastrowid

        email_msg = _make_email_msg(message_id="<unique-msg-id@test.com>")
        flight_data = {
            "flight_number": "LA8094",
            "departure_airport": "GRU",
            "departure_datetime": datetime(2025, 6, 1, 10, 0, 0, tzinfo=UTC),
            "arrival_airport": "LHR",
            "arrival_datetime": datetime(2025, 6, 1, 22, 0, 0, tzinfo=UTC),
        }

        flight_id = _insert_synced_flight(flight_data, email_msg, user_id)
        assert flight_id is not None

        with db_conn() as conn:
            row = conn.execute("SELECT * FROM flights WHERE id = ?", (flight_id,)).fetchone()
        assert row is not None
        assert row["flight_number"] == "LA8094"

    def test_duplicate_message_id_returns_none(self, test_db):
        from backend.database import db_write
        from backend.sync.pipeline import _insert_synced_flight

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('u2', 'h', 1)"
            )
            user_id = cur.lastrowid

        email_msg = _make_email_msg(message_id="<dup-msg@test.com>")
        flight_data = {
            "flight_number": "LA1111",
            "departure_airport": "GRU",
            "departure_datetime": datetime(2025, 6, 1, 10, 0, 0, tzinfo=UTC),
            "arrival_airport": "LHR",
            "arrival_datetime": datetime(2025, 6, 1, 22, 0, 0, tzinfo=UTC),
        }

        fid1 = _insert_synced_flight(flight_data, email_msg, user_id)
        fid2 = _insert_synced_flight(flight_data, email_msg, user_id)
        assert fid1 is not None
        assert fid2 is None  # duplicate

    def test_status_completed_for_past_flight(self, test_db):
        from backend.database import db_conn, db_write
        from backend.sync.pipeline import _insert_synced_flight

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('u3', 'h', 1)"
            )
            user_id = cur.lastrowid

        email_msg = _make_email_msg(message_id="<past-flight@test.com>")
        flight_data = {
            "flight_number": "LA2222",
            "departure_airport": "GRU",
            "departure_datetime": datetime(2020, 1, 1, 10, 0, 0, tzinfo=UTC),
            "arrival_airport": "LHR",
            "arrival_datetime": datetime(2020, 1, 1, 22, 0, 0, tzinfo=UTC),
        }

        fid = _insert_synced_flight(flight_data, email_msg, user_id)
        with db_conn() as conn:
            row = conn.execute("SELECT status FROM flights WHERE id = ?", (fid,)).fetchone()
        assert row["status"] == "completed"


class TestUpdateFlightFromBcbp:
    def test_updates_seat_and_cabin(self, test_db):
        import uuid

        from backend.database import db_conn, db_write
        from backend.sync.pipeline import _update_flight_from_bcbp

        now = datetime.now(UTC).isoformat()
        fid = str(uuid.uuid4())
        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('u', 'h', 1)"
            )
            user_id = cur.lastrowid
            conn.execute(
                "INSERT INTO flights (id, flight_number, departure_airport, departure_datetime, "
                "arrival_airport, arrival_datetime, user_id, created_at, updated_at) "
                "VALUES (?, 'LA1', 'GRU', '2025-06-01T10:00:00', 'LHR', '2025-06-01T22:00:00', ?, ?, ?)",
                (fid, user_id, now, now),
            )

        _update_flight_from_bcbp(fid, user_id, {"seat": "22A", "cabin_class": "economy"})

        with db_conn() as conn:
            row = conn.execute(
                "SELECT seat, cabin_class FROM flights WHERE id = ?", (fid,)
            ).fetchone()
        assert row["seat"] == "22A"
        assert row["cabin_class"] == "economy"

    def test_empty_bcbp_data_no_update(self, test_db):
        """If bcbp data has no relevant fields, no update is executed."""
        from backend.sync.pipeline import _update_flight_from_bcbp

        # Should not raise even with no updates
        _update_flight_from_bcbp("nonexistent-id", 1, {})


class TestProcessedEmails:
    """Raw is_email_processed/mark_email_processed CRUD now lives on SyncRepository
    (see test_sync_repository.py) — these tests cover _process_emails' use of it."""

    def _insert_user(self, conn, username="pe_user"):
        cur = conn.execute(
            f"INSERT INTO users (username, password_hash, is_admin) VALUES ('{username}', 'h', 1)"
        )
        return cur.lastrowid

    def test_process_emails_skips_processed_email(self, test_db):
        from backend.database import db_write
        from backend.sync.pipeline import _process_emails
        from backend.sync.repository import SyncRepository

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('pe_user5', 'h', 1)"
            )
            user_id = cur.lastrowid

        msg_id = "<already-done@test.com>"
        SyncRepository().mark_email_processed(user_id, msg_id)

        email_msg = _make_email_msg(message_id=msg_id, subject="Flight confirmation")

        with patch("backend.sync.pipeline.match_rule_to_email") as mock_match:
            result = _process_emails([email_msg], user_id)
            mock_match.assert_not_called()

        assert result["flights_created"] == 0

    def test_process_emails_marks_email_after_flight_insert(self, test_db):
        from datetime import UTC, datetime

        from backend.database import db_write
        from backend.sync.pipeline import _process_emails
        from backend.sync.repository import SyncRepository

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('pe_user6', 'h', 1)"
            )
            user_id = cur.lastrowid

        msg_id = "<new-flight@test.com>"
        email_msg = _make_email_msg(message_id=msg_id)

        flight_data = {
            "flight_number": "LA9999",
            "departure_airport": "GRU",
            "departure_datetime": datetime(2025, 8, 1, 10, 0, tzinfo=UTC),
            "arrival_airport": "LHR",
            "arrival_datetime": datetime(2025, 8, 1, 22, 0, tzinfo=UTC),
        }

        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=MagicMock()),
            patch("backend.sync.pipeline.extract_flights_from_email", return_value=[flight_data]),
            patch("backend.sync.pipeline.apply_airport_timezones", side_effect=lambda x: x),
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_boarding_pass_email", return_value=0),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=(0, 0)),
        ):
            result = _process_emails([email_msg], user_id)

        assert result["flights_created"] == 1
        assert SyncRepository().is_email_processed(user_id, msg_id) is True


class TestProcessBcbpEmail:
    def test_no_body_returns_zero(self, test_db):
        from backend.sync.pipeline import _process_bcbp_email

        email_msg = _make_email_msg(body="")
        legs, updated = _process_bcbp_email(email_msg, 1)
        assert legs == 0
        assert updated == 0

    def test_body_without_bcbp_returns_zero(self, test_db):
        from backend.sync.pipeline import _process_bcbp_email

        email_msg = _make_email_msg(body="Hello, your flight is confirmed.")
        legs, updated = _process_bcbp_email(email_msg, 1)
        assert legs == 0
        assert updated == 0


class TestApplyCancellations:
    """`_apply_cancellations` is the only path by which a cancellation email
    ever reaches a flight that is already stored. Every parser in the package
    refuses to *create* a cancelled leg; until this existed, nothing went back
    to the leg the booking confirmation had created weeks earlier."""

    @staticmethod
    def _user(username):
        from backend.database import db_write

        with db_write() as conn:
            return conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, 'h', 1)",
                (username,),
            ).lastrowid

    @staticmethod
    def _flight(user_id, *, number, ref, email_date, status="upcoming", manual=0):
        import uuid as _uuid

        from backend.database import db_write

        flight_id = str(_uuid.uuid4())
        with db_write() as conn:
            conn.execute(
                """INSERT INTO flights (
                       id, flight_number, booking_reference,
                       departure_airport, departure_datetime,
                       arrival_airport, arrival_datetime,
                       status, email_date, is_manually_added,
                       user_id, created_at, updated_at
                   ) VALUES (?, ?, ?, 'ARN', '2024-03-29T07:15:00+00:00',
                             'VIE', '2024-03-29T09:15:00+00:00', ?, ?, ?, ?, 'x', 'x')""",
                (flight_id, number, ref, status, email_date, manual, user_id),
            )
        return flight_id

    @staticmethod
    def _status(flight_id):
        from backend.database import db_conn

        with db_conn() as conn:
            return conn.execute("SELECT status FROM flights WHERE id = ?", (flight_id,)).fetchone()[
                "status"
            ]

    @staticmethod
    def _rule(records):
        rule = MagicMock()
        rule.cancellation_extractor = lambda email_msg: records
        return rule

    def test_a_booking_cancellation_marks_every_leg_under_that_reference(self, test_db):
        from backend.sync.pipeline import _apply_cancellations

        user_id = self._user("cancel_u1")
        out = self._flight(
            user_id, number="SK1", ref="QQ7RTX", email_date="2024-01-01T00:00:00+00:00"
        )
        back = self._flight(
            user_id, number="SK2", ref="QQ7RTX", email_date="2024-01-01T00:00:00+00:00"
        )
        other = self._flight(
            user_id, number="SK3", ref="OTHER1", email_date="2024-01-01T00:00:00+00:00"
        )

        email = _make_email_msg(subject="Cancellation Confirmation")
        n = _apply_cancellations(self._rule([{"booking_reference": "QQ7RTX"}]), email, user_id)

        assert n == 2
        assert self._status(out) == "cancelled"
        assert self._status(back) == "cancelled"
        assert self._status(other) == "upcoming"

    def test_a_leg_cancellation_leaves_its_siblings_alone(self, test_db):
        """Austrian cancels one flight out of a booking that holds the return
        too. Widening that to the booking would strike off a leg the traveller
        is still flying."""
        from backend.sync.pipeline import _apply_cancellations

        user_id = self._user("cancel_u2")
        outbound = self._flight(
            user_id, number="OS318", ref="SAMEREF", email_date="2024-01-01T00:00:00+00:00"
        )
        ret = self._flight(
            user_id, number="OS319", ref="SAMEREF", email_date="2024-01-01T00:00:00+00:00"
        )

        email = _make_email_msg(subject="Cancellation of your flight OS318")
        n = _apply_cancellations(
            self._rule([{"flight_number": "OS318", "departure_date": "2024-03-29"}]),
            email,
            user_id,
        )

        assert n == 1
        assert self._status(outbound) == "cancelled"
        assert self._status(ret) == "upcoming"

    def test_a_cancellation_older_than_the_flight_is_ignored(self, test_db):
        """An airline that cancels and rebooks often reissues under the same
        PNR, so a stored leg whose source email is *newer* than the cancellation
        describes the rebooking. Same "newer email wins" rule the pipeline
        already applies when a restated itinerary updates a stored flight."""
        from backend.sync.pipeline import _apply_cancellations

        user_id = self._user("cancel_u3")
        rebooked = self._flight(
            user_id, number="SK1", ref="QQ7RTX", email_date="2030-01-01T00:00:00+00:00"
        )

        email = _make_email_msg(subject="Cancellation Confirmation")
        n = _apply_cancellations(self._rule([{"booking_reference": "QQ7RTX"}]), email, user_id)

        assert n == 0
        assert self._status(rebooked) == "upcoming"

    def test_a_hand_typed_flight_is_still_cancellable(self, test_db):
        """A cancellation is a fact about the world, not about how the row
        reached the database. A manual flight has no source email to compare
        against, which must not exempt it."""
        from backend.sync.pipeline import _apply_cancellations

        user_id = self._user("cancel_u4")
        manual = self._flight(user_id, number="SK1", ref="QQ7RTX", email_date=None, manual=1)

        email = _make_email_msg(subject="Cancellation Confirmation")
        n = _apply_cancellations(self._rule([{"booking_reference": "QQ7RTX"}]), email, user_id)

        assert n == 1
        assert self._status(manual) == "cancelled"

    def test_re_reading_the_same_mail_changes_nothing(self, test_db):
        """A cancellation email is never marked processed (it creates no flight),
        so every incremental sync reads it again. The already-cancelled filter is
        what keeps that a no-op instead of a repeated write and a repeated push."""
        from backend.sync.pipeline import _apply_cancellations

        user_id = self._user("cancel_u5")
        self._flight(user_id, number="SK1", ref="QQ7RTX", email_date="2024-01-01T00:00:00+00:00")

        email = _make_email_msg(subject="Cancellation Confirmation")
        rule = self._rule([{"booking_reference": "QQ7RTX"}])
        assert _apply_cancellations(rule, email, user_id) == 1
        assert _apply_cancellations(rule, email, user_id) == 0

    def test_another_users_booking_is_untouched(self, test_db):
        from backend.sync.pipeline import _apply_cancellations

        mine = self._user("cancel_u6")
        theirs = self._user("cancel_u7")
        their_flight = self._flight(
            theirs, number="SK1", ref="QQ7RTX", email_date="2024-01-01T00:00:00+00:00"
        )

        email = _make_email_msg(subject="Cancellation Confirmation")
        n = _apply_cancellations(self._rule([{"booking_reference": "QQ7RTX"}]), email, mine)

        assert n == 0
        assert self._status(their_flight) == "upcoming"

    def test_an_airline_that_does_not_opt_in_is_skipped(self, test_db):
        from backend.sync.pipeline import _apply_cancellations

        rule = MagicMock()
        rule.cancellation_extractor = None
        assert _apply_cancellations(rule, _make_email_msg(), 1) == 0

    def test_a_failing_extractor_does_not_break_the_sync(self, test_db):
        from backend.sync.pipeline import _apply_cancellations

        rule = MagicMock()

        def _boom(email_msg):
            raise ValueError("bad mail")

        rule.cancellation_extractor = _boom
        assert _apply_cancellations(rule, _make_email_msg(), 1) == 0


class TestSchemaOrgFlightTier:
    """An airline with no rule, whose mail carries FlightReservation markup."""

    _MARKUP = """<div itemscope itemtype="http://schema.org/FlightReservation">
      <meta itemprop="reservationNumber" content="TESTR5">
      <div itemprop="reservationFor" itemscope itemtype="http://schema.org/Flight">
        <meta itemprop="flightNumber" content="1234">
        <div itemprop="airline" itemscope itemtype="http://schema.org/Airline">
          <meta itemprop="iataCode" content="ZZ"></div>
        <div itemprop="departureAirport" itemscope itemtype="http://schema.org/Airport">
          <meta itemprop="iataCode" content="ARN"></div>
        <meta itemprop="departureTime" content="2026-01-24T14:00:00+01:00">
        <div itemprop="arrivalAirport" itemscope itemtype="http://schema.org/Airport">
          <meta itemprop="iataCode" content="LHR"></div>
        <meta itemprop="arrivalTime" content="2026-01-24T15:30:00+00:00">
      </div></div>"""

    def _user(self, name):
        from backend.database import db_write

        with db_write() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, 'h', 1)",
                (name,),
            )
            return cur.lastrowid

    def _run(self, user_id, **patches):
        from backend.sync.pipeline import _process_emails

        email_msg = _make_email_msg(message_id=f"<schema-{user_id}@test>", html_body=self._MARKUP)
        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=None),
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=(0, 0)),
        ):
            return _process_emails([email_msg], user_id)

    def test_markup_creates_the_leg_in_utc(self, test_db):
        from backend.database import db_conn

        user_id = self._user("schema_user1")
        result = self._run(user_id)

        assert result["flights_created"] == 1
        with db_conn() as conn:
            row = conn.execute(
                "SELECT flight_number, departure_airport, arrival_airport, departure_datetime"
                " FROM flights WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        assert (row["flight_number"], row["departure_airport"], row["arrival_airport"]) == (
            "ZZ1234",
            "ARN",
            "LHR",
        )
        # 14:00+01:00 stored once as 13:00 UTC, not localised a second time
        assert row["departure_datetime"].startswith("2026-01-24T13:00")

    def test_not_consulted_when_the_rule_found_flights(self, test_db):
        from backend.sync.pipeline import _process_emails

        user_id = self._user("schema_user2")
        email_msg = _make_email_msg(message_id="<schema-rule@test>", html_body=self._MARKUP)
        flight = {
            "flight_number": "ZZ1234",
            "departure_airport": "ARN",
            "departure_datetime": datetime(2026, 1, 24, 13, 0, tzinfo=UTC),
            "arrival_airport": "LHR",
            "arrival_datetime": datetime(2026, 1, 24, 15, 30, tzinfo=UTC),
        }
        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=MagicMock()),
            patch("backend.sync.pipeline.extract_flights_from_email", return_value=[flight]),
            patch("backend.sync.pipeline.extract_flight_reservations") as schema_tier,
            patch("backend.sync.pipeline._apply_boarding_pass_details", return_value=0),
            patch("backend.sync.pipeline._apply_cancellations", return_value=0),
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=(0, 0)),
        ):
            _process_emails([email_msg], user_id)
        schema_tier.assert_not_called()


class TestLlmGate:
    """The LLM fallback only sees mailbox mail that may describe a flight.

    This gate replaced the blocked-sender list (migration 0042). Mail a person
    sends in on purpose — an uploaded .eml, an SMTP forward — skips it.
    """

    def _user(self, name):
        from backend.database import db_write

        with db_write() as conn:
            return conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, 'h', 0)",
                (name,),
            ).lastrowid

    def _run(self, user_id, email_msg, **kwargs):
        from backend.sync.pipeline import _process_emails

        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=None),
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=(0, 0)),
            patch("backend.integrations.llm.parser.llm_available", return_value=True),
            patch("backend.integrations.llm.parser.llm_extract_flights", return_value=[]) as llm,
        ):
            _process_emails([email_msg], user_id, use_llm=True, **kwargs)
        return llm

    def test_lodging_mail_never_reaches_the_llm(self, test_db):
        email_msg = _make_email_msg(
            message_id="<airbnb@test>",
            subject="Reservation confirmed - Lisbon",
            body="Your stay is confirmed. Confirmation code HMABC12345.",
        )
        llm = self._run(self._user("gate1"), email_msg)
        llm.assert_not_called()

    def test_a_booking_from_an_airline_with_no_rule_does(self, test_db):
        email_msg = _make_email_msg(
            message_id="<gol@test>",
            subject="Sua passagem foi emitida",
            body="Código da reserva: PVNQDY\nVoo G3 1234 GRU 07:10 FLN 08:25",
        )
        llm = self._run(self._user("gate2"), email_msg)
        llm.assert_called_once()

    def test_mail_sent_in_on_purpose_skips_the_gate(self, test_db):
        email_msg = _make_email_msg(
            message_id="<upload@test>",
            subject="Fwd: my trip",
            body="see below",
        )
        llm = self._run(self._user("gate3"), email_msg, llm_needs_flight_signal=False)
        llm.assert_called_once()


class TestLlmLedger:
    """A mailbox mail the LLM already read without a flight is not sent again
    while the parser version stays (migration 0051): the one-day look-back
    re-fetched it on every sync, minutes of CPU each time."""

    def _user(self, name):
        from backend.database import db_write

        with db_write() as conn:
            return conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, 'h', 0)",
                (name,),
            ).lastrowid

    def _mail(self, mid="<ledger@test>"):
        return _make_email_msg(
            message_id=mid,
            subject="Sua passagem foi emitida",
            body="Código da reserva: PVNQDY\nVoo G3 1234 GRU 07:10 FLN 08:25",
        )

    def _run(self, user_id, email_msg, *, side_effect=None, version=None, **kwargs):
        from backend.parsers import builtin_rules
        from backend.sync.pipeline import _process_emails

        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=None),
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=(0, 0)),
            patch("backend.integrations.llm.parser.llm_available", return_value=True),
            patch.object(builtin_rules, "PARSER_VERSION", version or builtin_rules.PARSER_VERSION),
            patch(
                "backend.integrations.llm.parser.llm_extract_flights",
                return_value=[],
                side_effect=side_effect,
            ) as llm,
        ):
            _process_emails([email_msg], user_id, use_llm=True, **kwargs)
        return llm

    def test_asked_once_per_parser_version(self, test_db):
        user_id = self._user("ledger1")
        assert self._run(user_id, self._mail()).call_count == 1
        assert self._run(user_id, self._mail()).call_count == 0
        # A new parser version gives it another try.
        assert self._run(user_id, self._mail(), version="new").call_count == 1

    def test_legs_the_validator_drops_count_as_nothing_found(self, test_db):
        """Like the LATAM requirements mail: a leg with no arrival time."""
        from backend.database import db_conn

        leg = {
            "flight_number": "LA4519",
            "departure_airport": "FLN",
            "arrival_airport": "ARN",
            "departure_datetime": datetime(2027, 1, 27, 23, 15, tzinfo=UTC),
            "arrival_datetime": None,
            "_times_already_utc": True,
        }
        user_id = self._user("ledger7")
        assert self._run(user_id, self._mail(), side_effect=lambda *a, **k: [leg]).call_count == 1
        assert self._run(user_id, self._mail()).call_count == 0
        with db_conn() as conn:
            assert conn.execute(
                "SELECT 1 FROM llm_attempts WHERE user_id = ?", (user_id,)
            ).fetchone()

    def test_trashing_forgets_the_mail(self, test_db):
        from backend.sync.repository import SyncRepository

        user_id = self._user("ledger8")
        self._run(user_id, self._mail())
        SyncRepository().forget_emails(user_id, ["<other@test>"])
        assert self._run(user_id, self._mail()).call_count == 0
        SyncRepository().forget_emails(user_id, ["<ledger@test>"])
        assert self._run(user_id, self._mail()).call_count == 1

    def test_per_user(self, test_db):
        self._run(self._user("ledger2"), self._mail())
        assert self._run(self._user("ledger3"), self._mail()).call_count == 1

    def test_unreachable_model_is_asked_again(self, test_db):
        from backend.integrations.llm.parser import LlmUnreachableError

        user_id = self._user("ledger4")
        self._run(user_id, self._mail(), side_effect=LlmUnreachableError("http://x"))
        assert self._run(user_id, self._mail()).call_count == 1

    def test_mail_sent_in_on_purpose_is_always_asked(self, test_db):
        user_id = self._user("ledger5")
        for _ in range(2):
            llm = self._run(user_id, self._mail(), llm_needs_flight_signal=False)
            assert llm.call_count == 1

    def test_full_sync_forgets_the_ledger(self, test_db):
        from backend.sync.repository import SyncRepository

        user_id = self._user("ledger6")
        self._run(user_id, self._mail())
        SyncRepository().reset_last_synced(user_id)
        assert self._run(user_id, self._mail()).call_count == 1


class TestKitineraryTier:
    """KDE Itinerary runs after the structural tiers and before the LLM, and
    only when everything above it found nothing (it is a subprocess per mail)."""

    def _user(self, name):
        from backend.database import db_write

        with db_write() as conn:
            return conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, 'h', 0)",
                (name,),
            ).lastrowid

    def _leg(self):
        return {
            "flight_number": "U28205",
            "departure_airport": "LGW",
            "arrival_airport": "LIS",
            "departure_datetime": datetime(2026, 3, 10, 7, 5, tzinfo=UTC),
            "arrival_datetime": datetime(2026, 3, 10, 9, 50, tzinfo=UTC),
            "airline_code": "U2",
            "airline_name": "easyJet",
            "booking_reference": "TEST42",
            "_times_already_utc": True,
        }

    def _run(self, user_id, *, schema_flights, kit_flights):
        from backend.sync.pipeline import _process_emails

        email_msg = _make_email_msg(
            message_id=f"<kit-{user_id}@test>",
            subject="Your booking EZY123",
            body="Booking reference TEST42 U2 8205 LGW LIS",
        )
        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=None),
            patch("backend.sync.pipeline.extract_gds_eticket", return_value=[]),
            patch("backend.sync.pipeline.extract_flight_reservations", return_value=schema_flights),
            patch(
                "backend.sync.pipeline.extract_kitinerary_flights", return_value=kit_flights
            ) as kit,
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=(0, 0)),
            patch("backend.integrations.llm.parser.llm_available", return_value=True),
            patch("backend.integrations.llm.parser.llm_extract_flights", return_value=[]) as llm,
        ):
            result = _process_emails([email_msg], user_id, use_llm=True)
        return result, kit, llm

    def test_runs_when_nothing_above_found_a_flight_and_stops_the_llm(
        self, test_db, seeded_airports_db
    ):
        result, kit, llm = self._run(
            self._user("kit1"), schema_flights=[], kit_flights=[self._leg()]
        )
        kit.assert_called_once()
        llm.assert_not_called()
        assert result["flights_created"] == 1

    def test_does_not_run_when_an_earlier_tier_found_flights(self, test_db, seeded_airports_db):
        _, kit, _ = self._run(self._user("kit2"), schema_flights=[self._leg()], kit_flights=[])
        kit.assert_not_called()

    def test_finding_nothing_leaves_the_llm_its_turn(self, test_db, seeded_airports_db):
        _, kit, llm = self._run(self._user("kit3"), schema_flights=[], kit_flights=[])
        kit.assert_called_once()
        llm.assert_called_once()


class TestReviewCandidates:
    """Only an email that produced nothing is considered for the review list."""

    def test_an_unread_booking_is_offered_and_a_read_one_is_not(self, test_db):
        from backend.sync.pipeline import _process_emails
        from backend.tests.email_review.helpers import email, make_user, seed_airports

        seed_airports(test_db)
        user_id = make_user(test_db)
        unread, read = email(), email()
        leg = {
            "flight_number": "O66175",
            "departure_airport": "FLN",
            "arrival_airport": "GRU",
            "departure_datetime": datetime(2018, 11, 16, 17, 40, tzinfo=UTC),
            "arrival_datetime": datetime(2018, 11, 16, 19, 0, tzinfo=UTC),
            "airline_code": "O6",
            "airline_name": "Avianca Brasil",
            "booking_reference": "PVNQDY",
            "_times_already_utc": True,
        }
        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=None),
            patch("backend.sync.pipeline.extract_gds_eticket", return_value=[]),
            patch(
                "backend.sync.pipeline.extract_flight_reservations",
                side_effect=lambda m: [dict(leg)] if m is read else [],
            ),
            patch("backend.sync.pipeline.extract_kitinerary_flights", return_value=[]),
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=(0, 0)),
        ):
            result = _process_emails([read, unread], user_id)
        # The read email stored O66175, so the unread one — about the same
        # flight — is not offered either: nothing reaches the list.
        assert result["flights_created"] == 1
        assert result["review_candidates"] == 0

    def test_an_unread_booking_alone_is_offered(self, test_db):
        from backend.sync.pipeline import _process_emails
        from backend.tests.email_review.helpers import email, make_user, seed_airports

        seed_airports(test_db)
        user_id = make_user(test_db)
        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=None),
            patch("backend.sync.pipeline.extract_gds_eticket", return_value=[]),
            patch("backend.sync.pipeline.extract_flight_reservations", return_value=[]),
            patch("backend.sync.pipeline.extract_kitinerary_flights", return_value=[]),
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=(0, 0)),
        ):
            result = _process_emails([email()], user_id)
        assert result["review_candidates"] == 1

    def test_a_save_that_fails_leaves_the_email_on_the_review_list(self, test_db):
        from backend.email_review.service import email_review_service
        from backend.sync.pipeline import _process_emails
        from backend.tests.email_review.helpers import email, make_user, seed_airports

        seed_airports(test_db)
        user_id = make_user(test_db)
        msg = email()
        assert email_review_service.consider(msg, user_id)
        leg = {
            "flight_number": "O66175",
            "departure_airport": "FLN",
            "arrival_airport": "GRU",
            "departure_datetime": datetime(2018, 11, 16, 17, 40, tzinfo=UTC),
            "arrival_datetime": datetime(2018, 11, 16, 19, 0, tzinfo=UTC),
            "airline_code": "O6",
            "airline_name": "Avianca Brasil",
            "_times_already_utc": True,
        }
        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=None),
            patch("backend.sync.pipeline.extract_gds_eticket", return_value=[]),
            patch("backend.sync.pipeline.extract_flight_reservations", return_value=[dict(leg)]),
            patch("backend.sync.pipeline.extract_kitinerary_flights", return_value=[]),
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=(0, 0)),
            patch("backend.sync.pipeline._insert_synced_flight", side_effect=RuntimeError("disk")),
        ):
            result = _process_emails([msg], user_id)
        assert result["flights_created"] == 0 and result["errors"]
        assert email_review_service.count_pending(user_id) == 1


class TestReceivedEmailsLog:
    """Mail sent in on purpose gets its outcome recorded (received_emails), so
    a guest who forwarded a booking can see what became of it."""

    def _user(self, name, address=None):
        from backend.database import db_write

        with db_write() as conn:
            return conn.execute(
                "INSERT INTO users (username, password_hash, is_admin, smtp_recipient_address)"
                " VALUES (?, 'h', 0, ?)",
                (name, address),
            ).lastrowid

    def _run(self, user_id, emails, legs, *, rule=None, log=lambda _m: True, bcbp=(0, 0)):
        from backend.sync.pipeline import _process_emails

        if rule is None:
            rule = MagicMock()
            rule.airline_name = "LATAM"
        with (
            patch("backend.sync.pipeline.match_rule_to_email", return_value=rule),
            patch("backend.sync.pipeline.extract_flights_from_email", return_value=legs),
            patch("backend.sync.pipeline.extract_gds_eticket", return_value=[]),
            patch("backend.sync.pipeline.extract_flight_reservations", return_value=[]),
            patch("backend.sync.pipeline.extract_kitinerary_flights", return_value=[]),
            patch("backend.sync.pipeline.apply_airport_timezones", side_effect=lambda x: x),
            patch("backend.sync.pipeline.auto_group_flights", return_value={}),
            patch("backend.sync.pipeline._process_boarding_pass_email", return_value=0),
            patch("backend.sync.pipeline._process_bcbp_email", return_value=bcbp),
            patch("backend.sync.pipeline._apply_boarding_pass_details", return_value=0),
            patch("backend.sync.pipeline._apply_cancellations", return_value=0),
            patch("backend.sync.pipeline._apply_schedule_change_notices", return_value=0),
        ):
            return _process_emails(emails, user_id, log_received=log)

    def _leg(self, arrival=True):
        return {
            "flight_number": "LA4519",
            "departure_airport": "FLN",
            "departure_datetime": datetime(2027, 1, 10, 10, 0, tzinfo=UTC),
            "arrival_airport": "GRU",
            "arrival_datetime": datetime(2027, 1, 10, 11, 10, tzinfo=UTC) if arrival else None,
        }

    def _items(self, user_id):
        from backend.received_emails import received_email_service

        return received_email_service.list_recent(user_id)

    def test_imported_flight(self, test_db):
        uid = self._user("rx1")
        self._run(uid, [_make_email_msg("<rx1@t>")], [self._leg()])
        [item] = self._items(uid)
        assert item["outcome"] == "imported" and item["detail"] == "LA4519 FLN→GRU"

    def test_leg_without_arrival_says_so(self, test_db):
        uid = self._user("rx2")
        self._run(uid, [_make_email_msg("<rx2@t>")], [self._leg(arrival=False)])
        [item] = self._items(uid)
        assert item["reason"] == "incomplete_legs"
        assert item["detail"] == "LA4519 FLN→GRU: missing departure or arrival time"

    def test_known_airline_without_itinerary(self, test_db):
        uid = self._user("rx3")
        self._run(uid, [_make_email_msg("<rx3@t>")], [])
        [item] = self._items(uid)
        assert (item["reason"], item["detail"]) == ("airline_no_itinerary", "LATAM")

    def test_nothing_recorded_without_log_received(self, test_db):
        uid = self._user("rx4")
        self._run(uid, [_make_email_msg("<rx4@t>")], [], log=None)
        assert self._items(uid) == []

    def test_only_what_the_predicate_picks(self, test_db):
        uid = self._user("rx5")
        mails = [_make_email_msg("<keep@t>"), _make_email_msg("<skip@t>")]
        self._run(uid, mails, [], log=lambda m: m.message_id == "<keep@t>")
        assert [i["message_id"] for i in self._items(uid)] == ["<keep@t>"]

    def test_routed_mail_is_recorded(self, test_db):
        from backend.sync.pipeline import _process_routed_emails

        uid = self._user("rx6")
        with patch(
            "backend.sync.pipeline._process_emails",
            return_value={
                "new_flight_ids": [],
                "flights_created": 0,
                "flights_updated": 0,
                "errors": [],
            },
        ) as pe:
            _process_routed_emails({uid: [_make_email_msg()]}, use_llm=False, skip_dedup=False)
        log = pe.call_args.kwargs["log_received"]
        assert log(_make_email_msg()) is True

    def test_boarding_pass_matching_no_stored_flight_is_not_an_import(self, test_db):
        uid = self._user("rx7")
        self._run(uid, [_make_email_msg("<rx7@t>")], [], bcbp=(1, 0))
        [item] = self._items(uid)
        assert item["outcome"] == "nothing"

    def test_a_copy_another_user_imported_is_not_an_import_here(self, test_db):
        owner, other = self._user("rx8"), self._user("rx9")
        msg = "<shared@t>"
        self._run(owner, [_make_email_msg(msg)], [self._leg()])
        self._run(other, [_make_email_msg(msg)], [self._leg()])
        [item] = self._items(other)
        assert item["outcome"] != "imported"

    def test_still_pending_review_stays_review(self, test_db):
        uid = self._user("rx10")
        with patch("backend.sync.pipeline.consider_for_review", return_value=True):
            self._run(uid, [_make_email_msg("<rv@t>")], [])
        with (
            patch("backend.sync.pipeline.consider_for_review", return_value=False),
            patch("backend.sync.pipeline.is_pending_review", return_value=True),
        ):
            self._run(uid, [_make_email_msg("<rv@t>")], [])
        [item] = self._items(uid)
        assert item["outcome"] == "review"

    def test_another_users_copy_still_reaches_review(self, test_db):
        owner, other = self._user("rx11"), self._user("rx12")
        msg = "<shared2@t>"
        self._run(owner, [_make_email_msg(msg)], [self._leg()])
        with patch("backend.sync.pipeline.consider_for_review", return_value=True) as offer:
            self._run(other, [_make_email_msg(msg)], [self._leg()])
        offer.assert_called_once()
        [item] = self._items(other)
        assert item["outcome"] == "review"


class TestImapFailureLogging:
    """One failed mailbox read is a warning; a day of them is an error."""

    def _reset(self):
        from backend.sync import pipeline

        pipeline._imap_failures.clear()
        pipeline._imap_failure_reported.clear()

    def _levels(self, caplog, user_id: int, times):
        from backend.sync.pipeline import _log_imap_failure

        caplog.clear()
        with caplog.at_level("WARNING", logger="backend.sync.pipeline"):
            for t in times:
                _log_imap_failure(user_id, "socket error: EOF", now=t)
        return [r.levelname for r in caplog.records]

    def test_a_single_failure_is_a_warning(self, caplog):
        self._reset()
        assert self._levels(caplog, 7, [datetime(2026, 12, 30, 16, 51, tzinfo=UTC)]) == ["WARNING"]

    def test_twenty_in_a_day_is_one_error_then_daily(self, caplog):
        from backend.sync.pipeline import IMAP_FAILURES_FOR_ERROR

        self._reset()
        start = datetime(2026, 12, 30, tzinfo=UTC)
        every_10_min = [start + timedelta(minutes=10 * i) for i in range(6 * 30)]  # 30 h down
        levels = self._levels(caplog, 7, every_10_min)
        # The 20th failure is the first error; failing on, one more a day
        # later, not one per run.
        assert levels.index("ERROR") == IMAP_FAILURES_FOR_ERROR - 1
        assert levels.count("ERROR") == 2

    def test_failures_spread_over_days_never_add_up(self, caplog):
        self._reset()
        start = datetime(2026, 12, 1, tzinfo=UTC)
        twice_a_day = [start + timedelta(hours=12 * i) for i in range(40)]
        assert "ERROR" not in self._levels(caplog, 7, twice_a_day)

    def test_each_mailbox_counts_on_its_own(self, caplog):
        from backend.sync.pipeline import IMAP_FAILURES_FOR_ERROR

        self._reset()
        start = datetime(2026, 12, 30, tzinfo=UTC)
        half = IMAP_FAILURES_FOR_ERROR // 2 + 1
        times = [start + timedelta(minutes=i) for i in range(half)]
        assert "ERROR" not in self._levels(caplog, 7, times) + self._levels(caplog, 8, times)
