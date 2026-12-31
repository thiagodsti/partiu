"""Tests for Italian and English easyJet confirmations."""

from datetime import UTC, datetime
from email import message_from_bytes
from pathlib import Path

import pytest

from backend.parsers.builtin_rules import get_builtin_rules
from backend.parsers.email_connector import (
    EmailMessage,
    _matches_flight_filter,
    decode_header_value,
    get_email_body_and_html,
)
from backend.parsers.engine import extract_flights_from_email, match_rule_to_email
from backend.parsers.shared import resolve_iata
from backend.tests.conftest import load_eml_as_email_message


@pytest.fixture(scope="module")
def easyjet_email():
    return load_eml_as_email_message("easyjet_anonymized.eml")


@pytest.fixture(scope="module")
def easyjet_rule(easyjet_email):
    rules = sorted(get_builtin_rules(), key=lambda rule: rule.priority, reverse=True)
    return match_rule_to_email(easyjet_email, rules)


@pytest.fixture(scope="module")
def easyjet_flights(easyjet_email, easyjet_rule, seeded_airports_db):
    assert easyjet_rule is not None, "No parsing rule matched the easyJet fixture"
    return extract_flights_from_email(easyjet_email, easyjet_rule)


class TestEasyJetParser:
    def test_rule_is_found(self, easyjet_rule):
        assert easyjet_rule is not None
        assert easyjet_rule.airline_name == "easyJet"

    def test_flight_count(self, easyjet_flights):
        assert len(easyjet_flights) == 2

    @pytest.mark.parametrize(
        ("index", "flight_number", "departure", "arrival", "depart_at", "arrive_at"),
        [
            (
                0,
                "EC9101",
                "MXP",
                "LIS",
                datetime(2026, 6, 14, 8, 15, tzinfo=UTC),
                datetime(2026, 6, 14, 10, 10, tzinfo=UTC),
            ),
            (
                1,
                "EC9102",
                "LIS",
                "MXP",
                datetime(2026, 6, 21, 11, 25, tzinfo=UTC),
                datetime(2026, 6, 21, 15, 10, tzinfo=UTC),
            ),
        ],
    )
    def test_leg_fields_and_booking_details(
        self, easyjet_flights, index, flight_number, departure, arrival, depart_at, arrive_at
    ):
        flight = easyjet_flights[index]
        assert flight["flight_number"] == flight_number
        assert flight["airline_code"] == "EC"
        assert flight["departure_airport"] == departure
        assert flight["arrival_airport"] == arrival
        assert flight["departure_datetime"] == depart_at
        assert flight["arrival_datetime"] == arrive_at
        assert flight["booking_reference"] == "TESTXYZ"
        assert flight["passenger_name"] == "Test Passenger"

    def test_direct_confirmation_is_in_imap_filter(self, easyjet_email, easyjet_rule):
        assert _matches_flight_filter(
            easyjet_email.sender, easyjet_email.subject, [easyjet_rule.sender_pattern]
        )

    def test_english_forward_uses_imap_body_and_extracts_both_legs(self, seeded_airports_db):
        fixture_path = Path(__file__).parent / "fixtures" / "easyjet_en_forwarded_anonymized.eml"
        msg = message_from_bytes(fixture_path.read_bytes())
        body, raw_html, pdfs, _ics = get_email_body_and_html(msg)
        forwarded = EmailMessage(
            message_id="easyjet-en-forward-fixture",
            sender=decode_header_value(msg.get("From") or ""),
            subject=decode_header_value(msg.get("Subject") or ""),
            body=body,
            date=datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
            html_body=raw_html or "",
            pdf_attachments=pdfs,
        )
        rule = match_rule_to_email(forwarded, get_builtin_rules())

        assert _matches_flight_filter(forwarded.sender, forwarded.subject, [])
        assert rule is not None
        assert rule.airline_name == "easyJet"
        flights = extract_flights_from_email(forwarded, rule)

        assert [flight["flight_number"] for flight in flights] == ["EC9201", "EC9202"]
        assert [
            (flight["departure_airport"], flight["arrival_airport"])
            for flight in flights
        ] == [("LIS", "MAD"), ("MAD", "LIS")]
        assert [flight["departure_datetime"] for flight in flights] == [
            datetime(2026, 7, 12, 8, 15, tzinfo=UTC),
            datetime(2026, 7, 19, 11, 25, tzinfo=UTC),
        ]
        assert [flight["arrival_datetime"] for flight in flights] == [
            datetime(2026, 7, 12, 10, 10, tzinfo=UTC),
            datetime(2026, 7, 19, 15, 10, tzinfo=UTC),
        ]
        assert [flight["booking_reference"] for flight in flights] == ["TESTABC", "TESTABC"]
        assert [flight["passenger_name"] for flight in flights] == [
            "Test Passenger",
            "Test Passenger",
        ]

    def test_forwarded_confirmation_matches_and_extracts_booking_reference(
        self, easyjet_email, seeded_airports_db
    ):
        forwarded = EmailMessage(
            message_id="easyjet-forward-test",
            sender="traveller@example.test",
            subject="Fwd: Itinerary",
            body=(
                "From: easyJet <noreply@easyjet.com>\n"
                "Subject: easyJet numero di prenotazione: TESTXYZ\n"
            ),
            date=easyjet_email.date,
            html_body=easyjet_email.html_body,
            pdf_attachments=[],
        )
        rule = match_rule_to_email(forwarded, get_builtin_rules())

        assert rule is not None
        assert rule.airline_name == "easyJet"
        assert _matches_flight_filter(forwarded.sender, forwarded.subject, [rule.sender_pattern])
        flights = extract_flights_from_email(forwarded, rule)
        assert [flight["flight_number"] for flight in flights] == ["EC9101", "EC9102"]
        assert [flight["booking_reference"] for flight in flights] == ["TESTXYZ", "TESTXYZ"]

    def test_missing_arrival_does_not_pair_with_next_leg(self, seeded_airports_db):
        rule = next(rule for rule in get_builtin_rules() if rule.airline_name == "easyJet")
        email = EmailMessage(
            message_id="easyjet-missing-arrival-test",
            sender="easyJet <noreply@easyjet.com>",
            subject="easyJet numero di prenotazione: TESTXYZ",
            body=(
                "Informazioni sui passeggeri e sul volo 1 di 2\n"
                "Da Milano Malpensa (MXP) a Lisboa (LIS)\n"
                "EJU 9101\n"
                "Partenza: domenica, 14 giugno 2026 08:15\n"
                "Informazioni sui passeggeri e sul volo 2 di 2\n"
                "Da Lisboa (LIS) a Milano Malpensa (MXP)\n"
                "EJU 9102\n"
                "Partenza: domenica, 21 giugno 2026 11:25\n"
                "Arrivo: domenica, 21 giugno 2026 15:10\n"
            ),
            date=datetime(2026, 1, 1, tzinfo=UTC),
            html_body="",
            pdf_attachments=[],
        )

        flights = extract_flights_from_email(email, rule)

        assert [flight["flight_number"] for flight in flights] == ["EC9102"]
        assert flights[0]["departure_airport"] == "LIS"
        assert flights[0]["arrival_airport"] == "MXP"

    def test_english_missing_arrival_does_not_pair_with_next_leg(self, seeded_airports_db):
        rule = next(rule for rule in get_builtin_rules() if rule.airline_name == "easyJet")
        email = EmailMessage(
            message_id="easyjet-en-missing-arrival-test",
            sender="Alex Example <alex@example.com>",
            subject="easyJet booking reference: TESTABC",
            body=(
                "Passenger & Flight details 1 of 2\n"
                "Lisbon (T1) to Madrid (Terminal 1)\n"
                "EJU9201\n"
                "Departs:\nSun 12 Jul 2026 08:15\n"
                "Passenger & Flight details 2 of 2\n"
                "Madrid (Terminal 1) to Lisbon (T1)\n"
                "EJU9202\n"
                "Departs:\nSun 19 Jul 2026 11:25\n"
                "Arrives:\nSun 19 Jul 2026 15:10\n"
                "Bag drop opens:\n09:25\n"
                "Mr Test Passenger\n"
                "Mrs Test Two\n"
            ),
            date=datetime(2026, 6, 1, tzinfo=UTC),
            html_body="",
            pdf_attachments=[],
        )

        flights = extract_flights_from_email(email, rule)

        assert [flight["flight_number"] for flight in flights] == ["EC9202"]
        assert flights[0]["departure_airport"] == "MAD"
        assert flights[0]["arrival_airport"] == "LIS"

    def test_indented_english_header_keeps_second_leg_when_first_arrival_is_missing(
        self, seeded_airports_db
    ):
        rule = next(rule for rule in get_builtin_rules() if rule.airline_name == "easyJet")
        email = EmailMessage(
            message_id="easyjet-indented-header-test",
            sender="easyJet <noreply@easyjet.com>",
            subject="easyJet booking reference: TESTABC",
            body=(
                "Passenger & Flight details 1 of 2\n"
                "Lisbon (T1) to Madrid (Terminal 1)\n"
                "EJU9201\n"
                "Departs: Sun 12 Jul 2026 08:15\n"
                "  Passenger & Flight details 2 of 2\n"
                "Madrid (Terminal 1) to Lisbon (T1)\n"
                "EJU9202\n"
                "Departs: Sun 19 Jul 2026 11:25\n"
                "Arrives: Sun 19 Jul 2026 15:10\n"
            ),
            date=datetime(2026, 6, 1, tzinfo=UTC),
            html_body="",
            pdf_attachments=[],
        )

        flights = extract_flights_from_email(email, rule)

        assert [flight["flight_number"] for flight in flights] == ["EC9202"]
        assert [(flight["departure_airport"], flight["arrival_airport"]) for flight in flights] == [
            ("MAD", "LIS")
        ]

    @pytest.mark.parametrize(
        ("prefix", "number", "expected_code"),
        [
            ("EC", "9302", "EC"),
            ("EZY", "9303", "U2"),
            ("U2", "9304", "U2"),
            ("EZS", "9305", "DS"),
            ("DS", "9306", "DS"),
        ],
    )
    def test_each_easyjet_brand_prefix_sets_its_carrier_code(
        self, seeded_airports_db, prefix, number, expected_code
    ):
        rule = next(rule for rule in get_builtin_rules() if rule.airline_name == "easyJet")
        email = EmailMessage(
            message_id=f"easyjet-brand-{prefix}-{number}",
            sender="easyJet <noreply@easyjet.com>",
            subject="easyJet booking reference: TESTABC",
            body=(
                "Passenger & Flight details 1 of 2\n"
                "Lisbon (T1) to Madrid (Terminal 1)\n"
                "EJU9301\n"
                "Departs: Sun 12 Jul 2026 08:15\n"
                "Arrives: Sun 12 Jul 2026 10:10\n"
                "Passenger & Flight details 2 of 2\n"
                "Madrid (Terminal 1) to Lisbon (T1)\n"
                f"{prefix.lower()} {number}\n"
                "Departs: Sun 19 Jul 2026 11:25\n"
                "Arrives: Sun 19 Jul 2026 15:10\n"
            ),
            date=datetime(2026, 6, 1, tzinfo=UTC),
            html_body="",
            pdf_attachments=[],
        )

        flights = extract_flights_from_email(email, rule)

        assert [flight["flight_number"] for flight in flights] == ["EC9301", f"{expected_code}{number}"]
        assert [flight["airline_code"] for flight in flights] == ["EC", expected_code]
        assert [
            (flight["departure_airport"], flight["arrival_airport"]) for flight in flights
        ] == [("LIS", "MAD"), ("MAD", "LIS")]

    @pytest.mark.parametrize(
        ("name", "expected"),
        [("Barcellona (Terminal 2C)", "BCN"), ("Ginevra (T1)", "GVA")],
    )
    def test_local_city_name_with_terminal_resolves_to_specific_airport(
        self, seeded_airports_db, name, expected
    ):
        assert resolve_iata(name) == expected

    def test_marketing_mail_from_easyjet_does_not_extract_flights(self, seeded_airports_db):
        rule = next(rule for rule in get_builtin_rules() if rule.airline_name == "easyJet")
        email = EmailMessage(
            message_id="easyjet-marketing-test",
            sender="easyJet <noreply@easyjet.com>",
            subject="Discover our latest holiday offers",
            body="Special offers and destinations. Book your next holiday today.",
            date=datetime(2026, 1, 1, tzinfo=UTC),
            html_body="",
            pdf_attachments=[],
        )

        assert extract_flights_from_email(email, rule) == []
