"""Mail routing by recipient (backend/sync/mail_routing.py).

Off by default: nothing changes until an admin marks their mailbox as the
collector. On, the collector's mail goes to the user it is addressed to, an
unknown address on the domain imports nowhere, and only the collector routes.
"""

import email
from datetime import UTC, datetime

import pytest

from backend.parsers.email_connector import EmailMessage, ImapFetchResult, message_recipients

BODY = "ELECTRONIC TICKET RECEIPT\nBOOKING REF: {ref}\nTP {num} / 10NOV ARN - LIS 19:05 22:35\n"
_numbers = iter(range(700, 800))


def _users(test_db):
    import backend.database as db_module

    conn = db_module.get_connection(test_db)
    now = datetime.now(UTC).isoformat()
    conn.executemany(
        """INSERT INTO users (id, username, password_hash, is_admin, created_at,
               smtp_recipient_address, smtp_allowed_senders) VALUES (?,?,?,?,?,?,?)""",
        [
            (1, "owner", "x", 1, now, "trips@example.com", ""),
            (2, "ana", "x", 0, now, "ana@example.com", "ana@gmail.test"),
            (3, "bob", "x", 0, now, "bob@example.com", ""),
        ],
    )
    conn.executemany(
        "INSERT OR IGNORE INTO airports (iata_code, name, city_name, country_code) VALUES (?,?,?,?)",
        [("ARN", "Stockholm Arlanda", "Stockholm", "SE"), ("LIS", "Lisbon", "Lisbon", "PT")],
    )
    conn.commit()
    from backend.parsers.shared import is_valid_iata, resolve_iata

    is_valid_iata.cache_clear()
    resolve_iata.cache_clear()
    return conn


def _creds(user_id=1):
    return {
        "id": user_id,
        "gmail_address": "box@gmail.test",
        "gmail_app_password": "x",
        "imap_host": "imap.example.com",
        "imap_port": 993,
    }


def _mail(ref, to, sender="tickets@airline.test", delivered=None):
    return EmailMessage(
        message_id=f"<{ref}@example.com>",
        sender=sender,
        subject="Electronic ticket receipt",
        body=BODY.format(ref=ref, num=next(_numbers)),
        date=datetime(2027, 8, 1, tzinfo=UTC),
        recipients=to,
        delivered_to=delivered or [],
    )


@pytest.fixture
def inbox(monkeypatch):
    mails: list[EmailMessage] = []

    def fetch(**_kwargs):
        return ImapFetchResult(success=True, emails=list(mails), error=None)

    monkeypatch.setattr("backend.sync.pipeline.fetch_emails_imap", fetch)
    return mails


def _refs_by_user(conn) -> dict[int, set[str]]:
    out: dict[int, set[str]] = {}
    for user_id, ref in conn.execute("SELECT user_id, booking_reference FROM flights"):
        out.setdefault(user_id, set()).add(ref)
    return out


class TestMessageRecipients:
    def test_visible_and_delivery_headers_apart(self):
        msg = email.message_from_string(
            "To: Ana <ANA@example.com>, x@y.test\n"
            "Cc: bob@example.com\n"
            "Delivered-To: box@gmail.test\n"
            "X-Forwarded-To: trips@example.com\n"
            "Subject: hi\n\nbody"
        )
        assert message_recipients(msg) == (
            ["ana@example.com", "x@y.test", "bob@example.com"],
            ["box@gmail.test", "trips@example.com"],
        )


@pytest.mark.usefixtures("test_db")
class TestRouting:
    def test_off_by_default_everything_stays_with_the_mailbox_owner(self, test_db, inbox):
        from backend.sync.pipeline import run_email_sync_for_user

        conn = _users(test_db)
        inbox.append(_mail("RTANA1", ["ana@example.com"], sender="ana@gmail.test"))
        run_email_sync_for_user(_creds())
        assert _refs_by_user(conn) == {1: {"RTANA1"}}

    def test_collector_routes_by_recipient(self, test_db, inbox):
        from backend.sync.mail_routing import set_collector
        from backend.sync.pipeline import run_email_sync_for_user

        conn = _users(test_db)
        set_collector(1, True)
        inbox.extend(
            [
                _mail("RTOWN1", ["trips@example.com"]),
                _mail("RTDIR1", ["box@gmail.test"]),  # no address on the domain
                _mail("RTANA1", ["ana@example.com"], sender="Ana <ana@gmail.test>"),
                _mail("RTBOB1", ["bob@example.com"], sender="anyone@else.test"),
                _mail("RTNOP1", ["anna@example.com"], sender="ana@gmail.test"),  # typo
                _mail("RTBAD1", ["ana@example.com"], sender="stranger@evil.test"),
            ]
        )
        summary = run_email_sync_for_user(_creds())
        assert summary["status"] == "success"
        assert _refs_by_user(conn) == {
            1: {"RTOWN1", "RTDIR1"},
            2: {"RTANA1"},
            3: {"RTBOB1"},  # empty allowed list: anyone, as in the SMTP server
        }
        assert set(summary["routed"]) == {2, 3}

    def test_typed_address_decides_over_delivery_headers(self, test_db, inbox):
        """A mistyped address routed into the mailbox through the collector's
        own address must not land in the collector's account; a Bcc copy,
        which names its address only in a delivery header, is routed."""
        from backend.sync.mail_routing import set_collector
        from backend.sync.pipeline import run_email_sync_for_user

        conn = _users(test_db)
        set_collector(1, True)
        inbox.extend(
            [
                _mail(
                    "RTTYP1",
                    ["anna@example.com"],
                    sender="ana@gmail.test",
                    delivered=["trips@example.com"],
                ),
                _mail(
                    "RTBCC1",
                    ["someone@else.test"],
                    sender="ana@gmail.test",
                    delivered=["ana@example.com"],
                ),
            ]
        )
        run_email_sync_for_user(_creds())
        assert _refs_by_user(conn) == {2: {"RTBCC1"}}

    def test_one_account_per_mail_the_first_that_qualifies(self, test_db):
        from backend.sync.mail_routing import route_emails, set_collector

        _users(test_db)
        set_collector(1, True)
        # Ana does not accept this sender, so Bob (next in the To line) gets it.
        to_both = _mail("RTTWO1", ["ana@example.com", "bob@example.com"], sender="x@y.test")
        assert route_emails([to_both], 1) == {3: [to_both]}

    def test_an_address_two_users_hold_routes_nowhere(self, test_db):
        from backend.sync.mail_routing import route_emails, set_collector

        conn = _users(test_db)
        conn.execute("UPDATE users SET smtp_recipient_address = 'BOB@example.com' WHERE id = 2")
        conn.commit()
        set_collector(1, True)
        assert route_emails([_mail("RTAMB1", ["bob@example.com"])], 1) == {}

    def test_full_sync_rereads_routed_mail(self, test_db, inbox, monkeypatch):
        import backend.sync.pipeline as pipeline
        from backend.sync.mail_routing import set_collector

        _users(test_db)
        set_collector(1, True)
        inbox.append(_mail("RTFUL1", ["bob@example.com"]))
        seen = []
        real = pipeline._process_emails

        def spy(emails, user_id, **kwargs):
            seen.append((user_id, kwargs.get("skip_dedup")))
            return real(emails, user_id, **kwargs)

        monkeypatch.setattr(pipeline, "_process_emails", spy)
        pipeline.run_email_sync_for_user(_creds())  # first: no checkpoint yet
        pipeline.run_email_sync_for_user(_creds())  # incremental
        assert [s for s in seen if s[0] == 3] == [(3, True), (3, False)]

    def test_delivery_headers_past_the_collector_hop(self, test_db):
        from backend.sync.mail_routing import route_emails, set_collector

        _users(test_db)
        set_collector(1, True)
        hop = _mail("RTHOP1", ["x@y.test"], delivered=["trips@example.com", "bob@example.com"])
        two = _mail("RTHOP2", ["x@y.test"], delivered=["ana@example.com", "bob@example.com"])
        assert route_emails([hop, two], 1) == {3: [hop]}

    def test_another_collector_meanwhile_routes_nothing(self, test_db):
        from backend.sync.mail_routing import route_emails, set_collector

        _users(test_db)
        set_collector(2, True)  # Ana's mailbox became the collector
        mails = [_mail("RTX1", ["bob@example.com"])]
        assert route_emails(mails, 1) == {1: mails}

    def test_a_failed_user_keeps_the_checkpoint(self, test_db, inbox, monkeypatch):
        import backend.sync.pipeline as pipeline
        from backend.sync.mail_routing import set_collector
        from backend.sync.repository import SyncRepository

        _users(test_db)
        set_collector(1, True)
        inbox.extend([_mail("RTOWN2", ["trips@example.com"]), _mail("RTBOB3", ["bob@example.com"])])
        real = pipeline._process_emails

        def flaky(emails, user_id, **kwargs):
            if user_id == 3:
                raise RuntimeError("disk full")
            return real(emails, user_id, **kwargs)

        monkeypatch.setattr(pipeline, "_process_emails", flaky)
        summary = pipeline.run_email_sync_for_user(_creds())
        assert summary["routed"][3]["failed"] is True
        assert summary["status"] == "error"
        state = SyncRepository().get_latest_state(1)
        assert state is not None
        assert state.status == "error"
        assert not state.last_synced_at

    def test_only_the_collector_routes(self, test_db, inbox):
        """Bob's own mailbox cannot put mail into the owner's account."""
        from backend.sync.mail_routing import set_collector
        from backend.sync.pipeline import run_email_sync_for_user

        conn = _users(test_db)
        set_collector(1, True)
        inbox.append(_mail("RTBOB2", ["trips@example.com"], sender="bob@example.com"))
        run_email_sync_for_user(_creds(user_id=3))
        assert _refs_by_user(conn) == {3: {"RTBOB2"}}

    def test_turning_off_only_clears_its_own_mailbox(self, test_db):
        from backend.sync.mail_routing import collector_user_id, set_collector

        _users(test_db)
        set_collector(1, True)
        set_collector(2, False)
        assert collector_user_id() == 1
        set_collector(1, False)
        assert collector_user_id() is None


@pytest.mark.usefixtures("test_db")
class TestFillAddresses:
    def _row(self, conn, user_id):
        return conn.execute(
            "SELECT smtp_recipient_address, smtp_allowed_senders FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

    def _guest(self, conn, user_id=4, username="cleo"):
        conn.execute(
            "INSERT INTO users (id, username, password_hash, is_admin) VALUES (?, ?, 'x', 0)",
            (user_id, username),
        )
        conn.commit()

    def test_nothing_without_a_collector(self, test_db):
        from backend.sync.mail_routing import fill_user_addresses

        conn = _users(test_db)
        self._guest(conn)
        fill_user_addresses(4)
        assert tuple(self._row(conn, 4)) == (None, None)

    def test_fills_empty_fields_only(self, test_db):
        from backend.sync.mail_routing import fill_user_addresses, set_collector

        conn = _users(test_db)
        set_collector(1, True)
        self._guest(conn)
        fill_user_addresses(4)
        # No allowed senders: anyone may mail the new address.
        assert tuple(self._row(conn, 4)) == ("cleo@example.com", None)
        # Ana already has both: nothing is overwritten.
        fill_user_addresses(2)
        assert tuple(self._row(conn, 2)) == ("ana@example.com", "ana@gmail.test")

    def test_username_that_makes_no_address(self, test_db):
        from backend.sync.mail_routing import fill_user_addresses, set_collector

        conn = _users(test_db)
        set_collector(1, True)
        self._guest(conn, username="cleo@elsewhere.test")
        fill_user_addresses(4)
        assert tuple(self._row(conn, 4)) == (None, None)

    def test_taken_address_with_spaces_is_left_empty(self, test_db):
        from backend.sync.mail_routing import fill_user_addresses, set_collector

        conn = _users(test_db)
        conn.execute("UPDATE users SET smtp_recipient_address = ' cleo@example.com ' WHERE id = 3")
        conn.commit()
        set_collector(1, True)
        self._guest(conn)
        fill_user_addresses(4)
        assert tuple(self._row(conn, 4)) == (None, None)

    def test_taken_address_is_left_empty(self, test_db):
        from backend.sync.mail_routing import fill_user_addresses, set_collector

        conn = _users(test_db)
        set_collector(1, True)
        self._guest(conn, username="trips")
        fill_user_addresses(4)
        assert tuple(self._row(conn, 4)) == (None, None)


@pytest.mark.usefixtures("test_db")
class TestSettings:
    def test_admin_turns_it_on_for_their_mailbox(self, test_db):
        from backend.settings.service import SettingsService
        from backend.sync.mail_routing import collector_user_id

        _users(test_db)
        service = SettingsService()
        owner = {"id": 1, "is_admin": True, "smtp_recipient_address": "trips@example.com"}
        service.update_settings(owner, {"mail_route_by_recipient": True})
        assert collector_user_id() == 1
        assert service.get_settings(owner).mail_route_by_recipient is True

    @pytest.mark.parametrize("address", ["", "trips@", "trips@localhost", "no-at.example.com"])
    def test_needs_a_full_recipient_address(self, test_db, address):
        from backend.settings.errors import ValidationError
        from backend.settings.service import SettingsService
        from backend.sync.mail_routing import collector_user_id

        _users(test_db)
        with pytest.raises(ValidationError):
            SettingsService().update_settings(
                {"id": 1, "is_admin": True, "smtp_recipient_address": address},
                {"mail_route_by_recipient": True},
            )
        assert collector_user_id() is None

    def test_collector_cannot_clear_its_address(self, test_db):
        from backend.settings.errors import ValidationError
        from backend.settings.service import SettingsService
        from backend.sync.mail_routing import set_collector

        conn = _users(test_db)
        set_collector(1, True)
        owner = {"id": 1, "is_admin": True, "smtp_recipient_address": "trips@example.com"}
        with pytest.raises(ValidationError):
            SettingsService().update_settings(owner, {"smtp_recipient_address": "trips@"})
        row = conn.execute("SELECT smtp_recipient_address FROM users WHERE id = 1").fetchone()
        assert row[0] == "trips@example.com"
        # Turning routing off in the same request lets it go.
        SettingsService().update_settings(
            owner, {"smtp_recipient_address": "", "mail_route_by_recipient": False}
        )

    def test_everyone_sees_that_routing_is_on(self, test_db):
        from backend.settings.service import SettingsService
        from backend.sync.mail_routing import set_collector

        _users(test_db)
        ana = {"id": 2, "username": "ana", "is_admin": False}
        assert SettingsService().get_settings(ana).mail_routing is False
        set_collector(1, True)
        settings = SettingsService().get_settings(ana)
        assert settings.mail_routing is True
        assert settings.mail_route_by_recipient is None

    def test_not_for_non_admins(self, test_db):
        from backend.settings.errors import AdminRequiredError
        from backend.settings.service import SettingsService

        _users(test_db)
        with pytest.raises(AdminRequiredError):
            SettingsService().update_settings(
                {"id": 2, "is_admin": False, "smtp_recipient_address": "ana@example.com"},
                {"mail_route_by_recipient": True},
            )


@pytest.mark.usefixtures("test_db")
class TestUsersApiRules:
    def test_no_two_users_with_one_address(self, test_db):
        from backend.users.errors import ValidationError
        from backend.users.service import UserService

        _users(test_db)
        with pytest.raises(ValidationError, match="already in use"):
            UserService().update_user(1, 3, None, "ANA@example.com", None)
        with pytest.raises(ValidationError, match="already in use"):
            UserService().create_user(1, "dora", "password1", False, "ana@example.com")

    def test_padding_of_any_kind_is_the_same_address(self, test_db):
        from backend.sync.mail_routing import route_emails, set_collector
        from backend.users.errors import ValidationError
        from backend.users.service import UserService

        conn = _users(test_db)
        conn.execute("UPDATE users SET smtp_recipient_address = '\tana@example.com\t' WHERE id = 2")
        conn.commit()
        with pytest.raises(ValidationError, match="already in use"):
            UserService().update_user(1, 3, None, "ana@example.com", None)
        set_collector(1, True)
        mail = _mail("RTPAD1", ["ana@example.com"], sender="ana@gmail.test")
        assert route_emails([mail], 1) == {2: [mail]}

    def test_collector_address_stays_full(self, test_db):
        from backend.sync.mail_routing import set_collector
        from backend.users.errors import ValidationError
        from backend.users.service import UserService

        _users(test_db)
        set_collector(1, True)
        with pytest.raises(ValidationError, match="routes mail"):
            UserService().update_user(1, 1, None, "trips@", None)
        UserService().update_user(1, 1, None, "box@example.com", None)  # still full: fine


class TestAddressedTo:
    def test_recipient_or_delivery_header(self):
        from types import SimpleNamespace

        from backend.sync.mail_routing import addressed_to

        to = SimpleNamespace(recipients=["Trips@Teda.work"], delivered_to=[])
        hop = SimpleNamespace(recipients=["x@y.z"], delivered_to=["trips@teda.work"])
        other = SimpleNamespace(recipients=["x@y.z"], delivered_to=[])
        assert addressed_to(to, "trips@teda.work")
        assert addressed_to(hop, " trips@teda.work")
        assert not addressed_to(other, "trips@teda.work")
        assert not addressed_to(to, "")
