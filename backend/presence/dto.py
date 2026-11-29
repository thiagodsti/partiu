"""The live stream's events, documented here since SSE has no response model.

``hello`` (first, once): ``{"type": "hello", "viewers": [...], "revision": n,
"changed": bool, "changed_by": str | null}`` — ``changed`` when the
``Last-Event-ID`` the browser reconnected with is behind someone else's write.
``presence``: ``{"type": "presence", "viewers": [{"user_id", "username", "page"}]}``.
``change``: ``{"type": "change", "revision": n, "by": str | null, "mine": bool}``.
Every event carries the SSE id ``<generation>:<revision>``.
"""
