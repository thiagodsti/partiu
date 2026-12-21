"""The shared label readers in `parsers/shared.py` — booking reference,
passenger and seat — in the languages their lists were missing."""

import pytest

from backend.parsers.shared import (
    _extract_booking_ref_text,
    _extract_passenger_text,
    _extract_seat_text,
)


class TestBookingReference:
    @pytest.mark.parametrize(
        "text",
        [
            "Référence de réservation : ABC123",
            "Reference de reservation: ABC123",
            "Numéro de dossier: ABC123",
            "Codice prenotazione: ABC123",
            "Codice di prenotazione ABC123",
        ],
    )
    def test_french_and_italian(self, text):
        assert _extract_booking_ref_text(text) == "ABC123"


class TestPassenger:
    @pytest.mark.parametrize(
        "text, name",
        [("Pasajero: Juan Perez", "Juan Perez"), ("Passeggero: Mario Rossi", "Mario Rossi")],
    )
    def test_spanish_and_italian(self, text, name):
        assert _extract_passenger_text(text) == name

    def test_a_passenger_count_is_not_a_name(self):
        assert _extract_passenger_text("Pasajeros 1") == ""

    def test_a_frequent_flyer_label_is_not_a_name(self):
        assert _extract_passenger_text("Hola Juan\nPasajero frecuente: 123456") == "Juan"
        text = "Pasajero frecuente: 123456\nPasajero: Juan Perez"
        assert _extract_passenger_text(text) == "Juan Perez"

    def test_the_turkish_label_is_not_read(self):
        # "Yolcu Adı": the second word is part of the label, not the name.
        assert _extract_passenger_text("Yolcu Adı\nAhmet Yilmaz") == ""


class TestSeat:
    @pytest.mark.parametrize(
        "text", ["Plats: 12A", "Sete 12A", "Sæde: 12A", "Sade 12A", "Koltuk 12A"]
    )
    def test_scandinavian_and_turkish(self, text):
        assert _extract_seat_text(text) == "12A"

    def test_the_word_without_a_seat_code_is_nothing(self):
        assert _extract_seat_text("Platsbokning 12345") == ""

    def test_a_label_inside_a_longer_word_is_nothing(self):
        assert _extract_seat_text("Parkeringsplats 12A") == ""


class TestSmtpForwardPrefix:
    """The SMTP server recognises the same prefixes as the IMAP filter,
    the Turkish dotted capital included."""

    @pytest.mark.parametrize("prefix", ["Fwd:", "ENC:", "İLT:"])
    def test_the_original_sender_is_recovered(self, prefix):
        from email.message import EmailMessage
        from unittest.mock import patch

        from backend import smtp_server

        msg = EmailMessage()
        msg["From"] = "friend@example.com"
        msg["Subject"] = f"{prefix} Booking"
        msg.set_content("From: noreply@airline.example\nYour flight")
        with (
            patch.object(
                smtp_server, "_extract_original_sender", return_value="noreply@airline.example"
            ) as extract,
            patch("backend.sync.pipeline.process_inbound_email") as process,
        ):
            smtp_server._process_raw_message(msg, "friend@example.com", user_id=1)
        extract.assert_called_once()
        assert process.call_args.args[0].sender == "noreply@airline.example"
