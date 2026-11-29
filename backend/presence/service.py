"""Presence and change counters for trips, kept in memory.

Two people planning one trip want to see each other there ("T" and "B" over the
page) and to see each other's edits without reloading. Both are short-lived
facts about *now*, so nothing here touches the database:

- **Presence.** A trip page sends a heartbeat every ``HEARTBEAT_SECONDS``; a
  viewer is present while their last one is younger than ``PRESENT_FOR``.
  Keyed per (trip, user, tab) so one person on a phone and a laptop is still
  one viewer, and closing one tab leaves the other.
- **Revision.** Every successful write under ``/api/trips/{id}/`` bumps the
  trip's counter and remembers who made it (``RevisionMiddleware``). A page
  that sees the counter move past what it last saw, by someone else, re-reads.

In memory on purpose: the app runs as one process, and losing all of it on a
restart costs only a fresh heartbeat (and one re-read, since the counter starts
again from 0, which a page treats as a change).
"""

import os
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field

# `PRESENCE_HEARTBEAT_SECONDS` exists for the E2E runner, which cannot wait
# 15 s per step; three missed beats and a viewer is gone.
HEARTBEAT_SECONDS = max(1, int(os.environ.get("PRESENCE_HEARTBEAT_SECONDS") or 15))
PRESENT_FOR = HEARTBEAT_SECONDS * 3.0
PAGES = frozenset({"trip", "plan", "today"})
# Bumps remembered per trip, to answer "did anyone else change it since N?".
HISTORY = 100


@dataclass
class _Seen:
    user_id: int
    username: str
    page: str
    at: float


@dataclass
class Revision:
    number: int
    by_user_id: int | None
    by_username: str | None
    # (number, user_id, username) of the latest bumps, oldest first.
    history: deque = field(default_factory=lambda: deque(maxlen=HISTORY))


class PresenceService:
    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        # Changes with every process: revision 3 before a restart and revision
        # 3 after it are different moments, and a page holding the old one
        # must re-read rather than compare numbers.
        self.generation = secrets.token_hex(6)
        self._lock = threading.Lock()
        # trip_id -> (user_id, tab) -> _Seen
        self._seen: dict[str, dict[tuple[int, str], _Seen]] = {}
        self._revisions: dict[str, Revision] = {}

    def _prune(self, trip_id: str, now: float) -> dict[tuple[int, str], _Seen]:
        seen = self._seen.get(trip_id, {})
        for key in [k for k, v in seen.items() if now - v.at > PRESENT_FOR]:
            del seen[key]
        if not seen:
            self._seen.pop(trip_id, None)
        return seen

    def beat(self, trip_id: str, user_id: int, username: str, tab: str, page: str) -> None:
        with self._lock:
            now = self._clock()
            self._prune(trip_id, now)
            self._seen.setdefault(trip_id, {})[(user_id, tab)] = _Seen(user_id, username, page, now)

    def leave(self, trip_id: str, user_id: int, tab: str) -> None:
        with self._lock:
            self._seen.get(trip_id, {}).pop((user_id, tab), None)
            self._prune(trip_id, self._clock())

    def others(self, trip_id: str, user_id: int) -> list[dict]:
        """Everyone else present, one entry per person (their latest tab)."""
        with self._lock:
            seen = self._prune(trip_id, self._clock())
            latest: dict[int, _Seen] = {}
            for s in seen.values():
                if s.user_id == user_id:
                    continue
                if s.user_id not in latest or s.at > latest[s.user_id].at:
                    latest[s.user_id] = s
        return [
            {"user_id": s.user_id, "username": s.username, "page": s.page}
            for s in sorted(latest.values(), key=lambda s: s.username.casefold())
        ]

    def bump(self, trip_id: str, user_id: int | None, username: str | None) -> None:
        with self._lock:
            rev = self._revisions.setdefault(trip_id, Revision(0, None, None))
            rev.number += 1
            rev.by_user_id, rev.by_username = user_id, username
            rev.history.append((rev.number, user_id, username))

    def revision(self, trip_id: str) -> Revision:
        with self._lock:
            rev = self._revisions.get(trip_id)
            return (
                Revision(rev.number, rev.by_user_id, rev.by_username)
                if rev
                else Revision(0, None, None)
            )

    def changed_by_others(
        self, trip_id: str, user_id: int, since: int | None, generation: str | None = None
    ) -> tuple[bool, str | None]:
        """Whether someone other than ``user_id`` wrote after revision ``since``,
        and the latest such author's name. A ``since`` the server cannot answer
        for — ahead of the counter (a restart) or older than the history —
        counts as changed, with no name: a needless re-read is cheap, a missed
        change is what this exists to prevent."""
        if since is None:
            return False, None
        if generation is not None and generation != self.generation:
            return True, None
        with self._lock:
            rev = self._revisions.get(trip_id)
            number = rev.number if rev else 0
            if since == number:
                return False, None
            if since > number or rev is None:
                return True, None
            history = list(rev.history)
        if not history or history[0][0] > since + 1:
            return True, None
        others = [h for h in history if h[0] > since and h[1] != user_id]
        return (True, others[-1][2]) if others else (False, None)

    def clear(self) -> None:
        """For tests."""
        with self._lock:
            self._seen.clear()
            self._revisions.clear()
            self.generation = secrets.token_hex(6)


presence_service = PresenceService()
