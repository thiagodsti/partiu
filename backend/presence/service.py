"""Who else has a trip open, and their changes, pushed as they happen.

Two people planning one trip want to see each other there ("T" and "B" over
the page) and each other's edits without reloading. A trip page opens one
Server-Sent Events stream (``GET /api/trips/{id}/live``); the open stream *is*
the presence — opening it is arriving, closing it (leaving the page, hiding
the tab, losing the network) is leaving — so there is no heartbeat to tune.

- **Presence**: every subscriber of a trip is told the list of the *other*
  people on it whenever someone arrives or leaves; one entry per person, their
  latest page (a phone and a laptop are one viewer).
- **Revision**: every successful write under the trip bumps its counter and
  remembers who made it (``RevisionMiddleware``). Each subscriber gets a
  ``change`` event, flagged ``mine`` for the writer's own streams. Event ids
  are ``<generation>:<revision>``, so a stream the browser reconnects (it sends
  ``Last-Event-ID``) is told about anything someone else wrote meanwhile —
  and a reconnect to a *restarted* server (another generation) always is.

In memory on purpose: the app runs as one process, these are facts about
*now*, and a restart costs one reconnect. Several workers would need a shared
broker; that is the change to make then, not a table now.

Thread-safety: writes are bumped from the request thread pool and the event
loop alike, so every queue is fed through its own loop's
``call_soon_threadsafe``.
"""

import asyncio
import itertools
import secrets
import threading
from collections import deque
from dataclasses import dataclass, field

# Bumps remembered per trip, to answer "did anyone else change it since N?".
HISTORY = 100
# Streams one account may hold open at once (tabs and devices together).
MAX_STREAMS_PER_USER = 12
PAGES = frozenset({"trip", "plan", "today"})


@dataclass(eq=False)
class Subscriber:
    trip_id: str
    user_id: int
    username: str
    page: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue
    order: int = 0
    # The profile as it was on arrival (migration 0048): the name others see
    # and the photo's version, or None for the username and the initial.
    display_name: str | None = None
    avatar_version: str | None = None

    def push(self, event: dict) -> None:
        try:
            self.loop.call_soon_threadsafe(self.queue.put_nowait, event)
        except RuntimeError:  # the loop is closed: the stream is gone
            pass


@dataclass
class Revision:
    number: int = 0
    # (number, user_id, username) of the latest bumps, oldest first.
    history: deque = field(default_factory=lambda: deque(maxlen=HISTORY))


class TooManyStreamsError(Exception):
    pass


class PresenceService:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[str, set[Subscriber]] = {}
        self._revisions: dict[str, Revision] = {}
        self._order = itertools.count()
        # Changes with every process: revision 3 before a restart and after it
        # are different moments.
        self.generation = secrets.token_hex(6)

    # ---- presence -----------------------------------------------------------

    def subscribe(
        self,
        trip_id: str,
        user_id: int,
        username: str,
        page: str,
        display_name: str | None = None,
        avatar_version: str | None = None,
    ) -> Subscriber:
        loop = asyncio.get_running_loop()
        sub = Subscriber(
            trip_id,
            user_id,
            username,
            page,
            loop,
            asyncio.Queue(),
            display_name=display_name,
            avatar_version=avatar_version,
        )
        with self._lock:
            mine = sum(1 for subs in self._subs.values() for s in subs if s.user_id == user_id)
            if mine >= MAX_STREAMS_PER_USER:
                raise TooManyStreamsError
            sub.order = next(self._order)
            self._subs.setdefault(trip_id, set()).add(sub)
        self._announce(trip_id)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        with self._lock:
            subs = self._subs.get(sub.trip_id)
            if subs is None or sub not in subs:
                return
            subs.discard(sub)
            if not subs:
                del self._subs[sub.trip_id]
        self._announce(sub.trip_id)

    def others(self, trip_id: str, user_id: int) -> list[dict]:
        """Everyone else on the trip, one entry per person (their latest tab)."""
        with self._lock:
            return self._others_locked(trip_id, user_id)

    def _others_locked(self, trip_id: str, user_id: int) -> list[dict]:
        subs = list(self._subs.get(trip_id, ()))
        latest: dict[int, Subscriber] = {}
        for s in subs:
            if s.user_id != user_id and (
                s.user_id not in latest or s.order > latest[s.user_id].order
            ):
                latest[s.user_id] = s
        return [
            {
                "user_id": s.user_id,
                "username": s.username,
                "display_name": s.display_name,
                "avatar_version": s.avatar_version,
                "page": s.page,
            }
            for s in sorted(
                latest.values(), key=lambda s: (s.display_name or s.username).casefold()
            )
        ]

    def _announce(self, trip_id: str) -> None:
        with self._lock:
            subs = list(self._subs.get(trip_id, ()))
            for s in subs:
                s.push({"type": "presence", "viewers": self._others_locked(trip_id, s.user_id)})

    # ---- revisions ----------------------------------------------------------

    def bump(self, trip_id: str, user_id: int | None, username: str | None) -> None:
        with self._lock:
            rev = self._revisions.setdefault(trip_id, Revision())
            rev.number += 1
            rev.history.append((rev.number, user_id, username))
            # Queued under the lock that numbered it, so two writes from two
            # threads reach every stream in revision order: a stream that
            # delivered revision N has delivered everything before it.
            for s in self._subs.get(trip_id, ()):
                s.push(
                    {
                        "type": "change",
                        "revision": rev.number,
                        "by": username,
                        "mine": user_id is not None and s.user_id == user_id,
                    }
                )

    def revision(self, trip_id: str) -> int:
        with self._lock:
            rev = self._revisions.get(trip_id)
            return rev.number if rev else 0

    def event_id(self, revision: int) -> str:
        return f"{self.generation}:{revision}"

    def changed_by_others(
        self, trip_id: str, user_id: int, last_event_id: str | None
    ) -> tuple[bool, str | None]:
        """Whether someone other than ``user_id`` wrote after the event the
        stream last saw, and the latest such author's name. An id the server
        cannot answer for — another generation (a restart), a revision ahead of
        the counter or older than the history, or garbage — counts as changed:
        a needless re-read is cheap, a missed change is what this prevents."""
        if not last_event_id:
            return False, None
        generation, _, number = last_event_id.partition(":")
        # isascii: "²" passes isdigit() and then fails int().
        if generation != self.generation or not (number.isascii() and number.isdigit()):
            return True, None
        since = int(number)
        with self._lock:
            rev = self._revisions.get(trip_id)
            current = rev.number if rev else 0
            history = list(rev.history) if rev else []
        if since == current:
            return False, None
        if since > current or not history or history[0][0] > since + 1:
            return True, None
        others = [h for h in history if h[0] > since and h[1] != user_id]
        return (True, others[-1][2]) if others else (False, None)

    def clear(self) -> None:
        """For tests."""
        with self._lock:
            self._subs.clear()
            self._revisions.clear()
            self.generation = secrets.token_hex(6)


presence_service = PresenceService()
