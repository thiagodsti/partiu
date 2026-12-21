import logging
import re
from urllib.parse import unquote


class CalendarFeedAccessLogFilter(logging.Filter):
    """Hide bearer tokens from Uvicorn's access log request target."""

    _path = re.compile(r"(/api/calendar-feeds/)[^/?\s]+")

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple):
            record.args = tuple(self._redact(value) for value in args)
        elif isinstance(args, dict):
            record.args = {key: self._redact(value) for key, value in args.items()}
        if isinstance(record.msg, str):
            record.msg = self._redact(record.msg)
        return True

    @classmethod
    def _redact(cls, value):
        if not isinstance(value, str):
            return value
        decoded = unquote(value)
        if cls._path.search(decoded):
            return cls._path.sub(r"\1[redacted]", decoded)
        return value
