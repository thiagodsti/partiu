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
they cannot be buffered and hashed. Neither is a response that brings its own
ETag (a file) buffered: it streams on, or, when it matches, is drained
without being kept.
"""

import hashlib
import re

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_ENCODING_SUFFIXES = ("-zstd", "-gzip", "-br", "-deflate")
# One entry of an If-None-Match list: "*" or a whole entity tag. A tag may
# contain commas, so the list is read tag by tag, never split at commas.
_TAG = re.compile(r'\*|(?:W/)?"[^"]*"')
# What a 304 keeps of the 200 it stands for (RFC 9110 §15.4.5).
_KEPT_ON_304 = ("etag", "cache-control", "vary", "content-location", "expires", "date")


def _opaque(tag: str) -> str:
    """The comparable part of an entity tag: no W/, no quotes, no encoding suffix."""
    tag = tag.strip()
    if tag.startswith("W/"):
        tag = tag[2:]
    tag = tag[1:-1] if len(tag) >= 2 and tag[0] == tag[-1] == '"' else tag
    for suffix in _ENCODING_SUFFIXES:
        if tag.endswith(suffix):
            return tag[: -len(suffix)]
    return tag


def matches(if_none_match: str, etag: str) -> bool:
    """Whether an If-None-Match header names this ETag (weak comparison)."""
    wanted = _opaque(etag)
    return any(t == "*" or _opaque(t) == wanted for t in _TAG.findall(if_none_match))


def _not_modified(headers: Headers) -> list[Message]:
    kept = MutableHeaders({k: v for k, v in headers.items() if k in _KEPT_ON_304})
    return [
        {"type": "http.response.start", "status": 304, "headers": kept.raw},
        {"type": "http.response.body", "body": b""},
    ]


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
        # "pass": forward as is; "drain": swallow (a 304 was sent instead);
        # "buffer": collect the body to hash it.
        mode = "buffer"

        async def wrapped(message: Message) -> None:
            nonlocal start, mode
            if mode == "pass":
                await send(message)
                return
            if mode == "drain":
                return
            if message["type"] == "http.response.start":
                headers = Headers(raw=message["headers"])
                if message["status"] != 200 or headers.get("content-type", "").startswith(
                    "text/event-stream"
                ):
                    mode = "pass"
                    await send(message)
                    return
                own = headers.get("etag")
                if own is not None:
                    # The route tagged it already: no need to see the body.
                    if if_none_match and matches(if_none_match, own):
                        mode = "drain"
                        for m in _not_modified(headers):
                            await send(m)
                    else:
                        mode = "pass"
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
            chunks.clear()
            headers = MutableHeaders(raw=start["headers"])
            etag = f'W/"{hashlib.blake2b(body, digest_size=12).hexdigest()}"'
            headers["etag"] = etag
            if if_none_match and matches(if_none_match, etag):
                for m in _not_modified(headers):
                    await send(m)
                return
            await send(start)
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, wrapped)
