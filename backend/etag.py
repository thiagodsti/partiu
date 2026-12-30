"""Conditional GETs for the API: answer "not modified" when nothing changed.

The app keeps an offline copy of every trip and brings it up to date in the
background, which used to mean downloading all of it again each time. Every
successful ``GET /api/…`` now carries an ETag — a hash of its body, or the one
the route set itself (files, avatars) — and a request that sends it back in
``If-None-Match`` gets a bodiless 304 when the body is still the same. The
work on the server is unchanged; what crosses the network (from Sweden to a
phone in Brazil) is a few bytes instead of the whole response.

The ETags are weak: the body is compared after the app's JSON encoding, and
the proxies in front (Caddy, Cloudflare) compress it and may mark or suffix the
tag, so ``If-None-Match`` is compared loosely (RFC 9110's weak comparison,
ignoring a ``-zstd``/``-gzip``/``-br`` suffix a compressing proxy added).

Streams (``text/event-stream``) pass through untouched: they never end, so
they cannot be buffered and hashed.
"""

import hashlib

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_ENCODING_SUFFIXES = ("-zstd", "-gzip", "-br", "-deflate")


def _opaque(tag: str) -> str:
    """The comparable part of an entity tag: no W/, no quotes, no encoding suffix."""
    tag = tag.strip()
    if tag.startswith("W/"):
        tag = tag[2:]
    tag = tag.strip('"')
    for suffix in _ENCODING_SUFFIXES:
        if tag.endswith(suffix):
            return tag[: -len(suffix)]
    return tag


def matches(if_none_match: str, etag: str) -> bool:
    """Whether an If-None-Match header names this ETag (weak comparison)."""
    wanted = _opaque(etag)
    return any(t.strip() == "*" or _opaque(t) == wanted for t in if_none_match.split(","))


class ETagMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "GET"
            or not scope["path"].startswith("/api/")
        ):
            await self.app(scope, receive, send)
            return

        if_none_match = Headers(scope=scope).get("if-none-match")
        start: Message | None = None
        chunks: list[bytes] = []
        passthrough = False

        async def wrapped(message: Message) -> None:
            nonlocal start, passthrough
            if passthrough:
                await send(message)
                return
            if message["type"] == "http.response.start":
                headers = Headers(raw=message["headers"])
                if message["status"] != 200 or headers.get("content-type", "").startswith(
                    "text/event-stream"
                ):
                    passthrough = True
                    await send(message)
                    return
                start = message
                return
            if message["type"] != "http.response.body" or start is None:
                await send(message)
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body", False):
                return
            body = b"".join(chunks)
            headers = MutableHeaders(raw=start["headers"])
            etag = headers.get("etag")
            if etag is None:
                digest = hashlib.blake2b(body, digest_size=12).hexdigest()
                etag = f'W/"{digest}"'
                headers["etag"] = etag
            if if_none_match and matches(if_none_match, etag):
                kept = {
                    k: v
                    for k, v in headers.items()
                    if k in ("etag", "cache-control", "vary", "content-location", "expires", "date")
                }
                await send(
                    {
                        "type": "http.response.start",
                        "status": 304,
                        "headers": MutableHeaders(kept).raw,
                    }
                )
                await send({"type": "http.response.body", "body": b""})
                return
            await send(start)
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, wrapped)
