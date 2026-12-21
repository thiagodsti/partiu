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
