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
        ordinary = logging.LogRecord(
            "uvicorn.access", logging.INFO, "", 0, "%s", ("/other/%2Fpath",), None
        )
        assert filter_.filter(ordinary)
        assert ordinary.getMessage() == "/other/%2Fpath"
