import logging
import re


def _encoded_char(value: str) -> str:
    return rf"(?:{re.escape(value)}|%{ord(value):02X})"


class CalendarFeedAccessLogFilter(logging.Filter):
    """Hide bearer tokens from Uvicorn's access log request target."""

    # Match path separators and the hyphen even when a proxy/client encoded
    # them. Keep the matched spelling so the rest of the request target stays
    # byte-for-byte as it arrived.
    _path = re.compile(
        "("
        + "".join(_encoded_char(c) for c in "/api/calendar-feeds/")
        + ")"
        + r"(?:[^/%\s]|%(?!2f))+",
        re.IGNORECASE,
    )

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
        value = value.replace("\r", "").replace("\n", "")
        path, separator, query = value.partition("?")
        path = cls._path.sub(r"\1[redacted]", path)
        return path + separator + query
