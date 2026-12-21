"""Tests for the month names `parse_flight_date` reads (`engine.month_number`).

They come from CLDR rather than from a hand-kept list of words: long names in
every language, three-letter ones only in `SHORT_MONTH_LANGUAGES`.
"""

from datetime import date

from backend.parsers.engine import month_number, parse_flight_date

# Every name the hand-kept list held before CLDR replaced it, with its month.
# None of them may change meaning.
_PREVIOUS_LIST = {
    "janeiro": 1, "fevereiro": 2, "março": 3, "abril": 4, "maio": 5, "junho": 6,
    "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11,
    "dezembro": 12, "fev": 2, "abr": 4, "mai": 5, "ago": 8, "set": 9, "out": 10,
    "dez": 12, "enero": 1, "febrero": 2, "marzo": 3, "mayo": 5, "junio": 6,
    "julio": 7, "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
    "ene": 1, "dic": 12, "märz": 3, "oktober": 10, "dezember": 12, "mär": 3,
    "marts": 3, "maj": 5, "juni": 6, "juli": 7, "augusti": 8, "okt": 10, "des": 12,
    "ocak": 1, "şubat": 2, "subat": 2, "mart": 3, "nisan": 4, "mayıs": 5,
    "mayis": 5, "haziran": 6, "temmuz": 7, "ağustos": 8, "agustos": 8, "eylül": 9,
    "eylul": 9, "ekim": 10, "kasım": 11, "kasim": 11, "aralık": 12, "aralik": 12,
    "january": 1, "feb": 2, "march": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12, "december": 12,
}  # fmt: skip


class TestMonthNumber:
    def test_every_name_of_the_old_list_keeps_its_month(self):
        changed = {
            name: month_number(name)
            for name, month in _PREVIOUS_LIST.items()
            if month_number(name) != month
        }
        assert changed == {}

    def test_swedish_names_the_old_list_missed(self):
        assert month_number("januari") == 1
        assert month_number("februari") == 2
        assert month_number("mars") == 3

    def test_case_dots_and_accents_do_not_matter(self):
        assert month_number("MARS") == 3
        assert month_number("févr.") == 2
        assert month_number("fevr") == 2
        assert month_number("ARALIK") == 12  # Turkish capital I, dotless when lower

    def test_long_names_in_any_language(self):
        assert month_number("stycznia") == 1  # Polish, genitive
        assert month_number("kesäkuuta") == 6  # Finnish, partitive
        assert month_number("listopadu") == 11  # Czech
        assert month_number("ottobre") == 10  # Italian
        assert month_number("dubna") == 4  # Czech April

    def test_a_name_two_languages_disagree_on_takes_the_majority(self):
        # November in Polish and Czech, October in Croatian.
        assert month_number("listopad") == 11

    def test_airport_codes_from_other_languages_are_not_months(self):
        # Polish abbreviations ("gru", "lis") are Guarulhos and Lisbon here.
        assert month_number("gru") is None
        assert month_number("lis") is None
        assert month_number("sk") is None


class TestParseFlightDate:
    def test_swedish(self):
        assert parse_flight_date("21 mars 2027") == date(2027, 3, 21)
        assert parse_flight_date("5 januari 2027") == date(2027, 1, 5)

    def test_other_languages(self):
        assert parse_flight_date("23 stycznia 2026") == date(2026, 1, 23)
        assert parse_flight_date("4 kesäkuuta 2026") == date(2026, 6, 4)

    def test_turkish_letters_outside_latin_1(self):
        # "ş", "ı" and "ğ" fell outside the old [A-Za-zÀ-ÿ] pattern, so these
        # five months never parsed for Turkish Airlines or Pegasus.
        assert parse_flight_date("16 Şubat 2026") == date(2026, 2, 16)
        assert parse_flight_date("16 Mayıs 2026") == date(2026, 5, 16)
        assert parse_flight_date("16 Ağustos 2026") == date(2026, 8, 16)
        assert parse_flight_date("16 Kasım 2026") == date(2026, 11, 16)
        assert parse_flight_date("16 Aralık 2026") == date(2026, 12, 16)

    def test_a_flight_number_is_still_not_a_date(self):
        # The SAS trap: "<day> <word> <four digits>".
        assert parse_flight_date("5 SK 2601") is None
        assert parse_flight_date("5 GRU 2026") is None

    def test_the_formats_it_already_read(self):
        assert parse_flight_date("16 de mar. de 2026") == date(2026, 3, 16)
        assert parse_flight_date("Mar 16, 2026") == date(2026, 3, 16)
        assert parse_flight_date("Wed, 23 Apr 2025") == date(2025, 4, 23)
        assert parse_flight_date("2026-03-16") == date(2026, 3, 16)

    def test_a_leading_weekday_in_any_language(self):
        assert parse_flight_date("Wed, 23 Apr 2025") == date(2025, 4, 23)
        assert parse_flight_date("qua., 23 de abr. de 2025") == date(2025, 4, 23)
        assert parse_flight_date("mié, 23 abr 2025") == date(2025, 4, 23)
        assert parse_flight_date("ons 23 apr 2025") == date(2025, 4, 23)
        assert parse_flight_date("Mi., 23. Apr. 2025") == date(2025, 4, 23)

    def test_a_weekday_that_is_also_a_month_does_not_eat_the_month(self):
        # "mar" is Tuesday in Spanish; "Mar 16, 2026" is still March.
        assert parse_flight_date("Mar 16, 2026") == date(2026, 3, 16)

    def test_a_weekday_does_not_turn_a_flight_number_into_a_date(self):
        assert parse_flight_date("Tuesday 5 SK 2601") is None

    def test_compact_dates_in_any_language(self):
        assert parse_flight_date("24JAN2019") == date(2019, 1, 24)
        assert parse_flight_date("24JAN19") == date(2019, 1, 24)
        assert parse_flight_date("23FEV2026") == date(2026, 2, 23)
        assert parse_flight_date("23OKT2026") == date(2026, 10, 23)

    def test_two_digit_years(self):
        assert parse_flight_date("Wed, 23 Apr 25") == date(2025, 4, 23)
        # strptime's pivot, which the old fallback used: 69-99 are 19xx.
        assert parse_flight_date("24JAN19") == date(2019, 1, 24)
        assert parse_flight_date("24JAN68") == date(2068, 1, 24)
        assert parse_flight_date("24JAN69") == date(1969, 1, 24)
        assert parse_flight_date("24 Jan 99") == date(1999, 1, 24)

    def test_a_hyphenated_weekday(self):
        for weekday in (
            "segunda-feira",
            "terça-feira",
            "quarta-feira",
            "quinta-feira",
            "sexta-feira",
        ):
            assert parse_flight_date(f"{weekday}, 23 de abr. de 2025") == date(2025, 4, 23)

    def test_a_clock_is_not_a_two_digit_year(self):
        # Hertz and Sixt pass date-and-time lines: the 15 here is an hour.
        assert parse_flight_date("16 Nov 15:40") is None
        assert parse_flight_date("16 Nov 2026 15:40") == date(2026, 11, 16)

    def test_names_written_with_combining_marks(self):
        # Hindi writes vowels as marks, which `re` does not count as letters.
        assert month_number("फ़रवरी") == 2
        assert parse_flight_date("16 फ़रवरी 2026") == date(2026, 2, 16)

    def test_an_impossible_day_is_none(self):
        assert parse_flight_date("31 Feb 2026") is None

    def test_a_weekday_before_a_month_name(self):
        # Hertz and Sixt: "Fri, Mar 29, 2024".
        assert parse_flight_date("Fri, Mar 29, 2024") == date(2024, 3, 29)
        assert parse_flight_date("Friday, March 29, 2024") == date(2024, 3, 29)


class TestLineDatetime:
    def test_turkish_letters_in_a_line(self):
        from backend.parsers.shared import extract_line_datetime

        assert extract_line_datetime("16 Şubat 2026 14:30") == (date(2026, 2, 16), "14:30")
