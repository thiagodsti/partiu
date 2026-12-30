import logging

from backend.calendar_subscriptions.access_log import CalendarFeedAccessLogFilter


class TestCalendarFeedAccessLog:
    def test_redacts_encoded_path_and_preserves_unrelated_request(self):
        filter_ = CalendarFeedAccessLogFilter()
        record = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            "",
            0,
            "%s",
            ("/api/calendar-feeds/secret/travel.ics?x=1",),
            None,
        )
        assert filter_.filter(record)
        assert "secret" not in record.getMessage()
        assert record.getMessage() == "/api/calendar-feeds/[redacted]/travel.ics?x=1"
        ordinary = logging.LogRecord(
            "uvicorn.access", logging.INFO, "", 0, "%s", ("/other/%2Fpath",), None
        )
        assert filter_.filter(ordinary)
        assert ordinary.getMessage() == "/other/%2Fpath"

    def test_redacts_encoded_prefix_and_encoded_segment_separator_without_decoding(self):
        filter_ = CalendarFeedAccessLogFilter()
        exact = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            "",
            0,
            "%s",
            ("/api/calendar%2Dfeeds/secret/travel.ics",),
            None,
        )
        assert filter_.filter(exact)
        assert exact.getMessage() == "/api/calendar%2Dfeeds/[redacted]/travel.ics"
        target = "/api/calendar%2Dfeeds/secret%2Ftail/travel.ics?x=%0Akeep&next=/api/calendar-feeds/keep/token\r\n"
        record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, "%s", (target,), None)
        assert filter_.filter(record)
        assert record.getMessage() == (
            "/api/calendar%2Dfeeds/[redacted]%2Ftail/travel.ics"
            "?x=%0Akeep&next=/api/calendar-feeds/keep/token"
        )

    def test_encoded_line_breaks_stay_encoded_in_redacted_path(self):
        record = logging.LogRecord(
            "uvicorn.access",
            logging.INFO,
            "",
            0,
            "%s",
            ("/api/calendar-feeds/secret/tail%0D%0A/travel.ics",),
            None,
        )
        assert CalendarFeedAccessLogFilter().filter(record)
        assert record.getMessage() == "/api/calendar-feeds/[redacted]/tail%0D%0A/travel.ics"
