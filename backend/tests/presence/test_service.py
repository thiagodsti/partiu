"""PresenceService: subscribers are the presence, writes are pushed to them."""

import asyncio

import pytest

from backend.presence.service import (
    HISTORY,
    MAX_STREAMS_PER_USER,
    PresenceService,
    TooManyStreamsError,
)


async def _drain(sub) -> list[dict]:
    await asyncio.sleep(0)  # let call_soon_threadsafe callbacks run
    out = []
    while not sub.queue.empty():
        out.append(sub.queue.get_nowait())
    return out


class TestPresence:
    def test_arriving_and_leaving_is_told_to_the_others(self):
        async def run():
            p = PresenceService()
            thiago = p.subscribe("t", 1, "thiago", "plan")
            await _drain(thiago)
            barbara = p.subscribe("t", 2, "barbara", "trip")
            assert (await _drain(thiago))[-1] == {
                "type": "presence",
                "viewers": [
                    {
                        "user_id": 2,
                        "username": "barbara",
                        "display_name": None,
                        "avatar_version": None,
                        "page": "trip",
                    }
                ],
            }
            assert p.others("t", 2) == [
                {
                    "user_id": 1,
                    "username": "thiago",
                    "display_name": None,
                    "avatar_version": None,
                    "page": "plan",
                }
            ]
            p.unsubscribe(barbara)
            assert (await _drain(thiago))[-1] == {"type": "presence", "viewers": []}

        asyncio.run(run())

    def test_two_tabs_are_one_person_on_their_latest_page(self):
        async def run():
            p = PresenceService()
            p.subscribe("t", 2, "barbara", "today")
            laptop = p.subscribe("t", 2, "barbara", "plan")
            assert p.others("t", 1) == [
                {
                    "user_id": 2,
                    "username": "barbara",
                    "display_name": None,
                    "avatar_version": None,
                    "page": "plan",
                }
            ]
            p.unsubscribe(laptop)
            assert p.others("t", 1)[0]["page"] == "today"

        asyncio.run(run())

    def test_trips_are_separate(self):
        async def run():
            p = PresenceService()
            p.subscribe("t1", 2, "barbara", "plan")
            assert p.others("t2", 1) == []

        asyncio.run(run())

    def test_one_account_cannot_hold_unbounded_streams(self):
        async def run():
            p = PresenceService()
            for _ in range(MAX_STREAMS_PER_USER):
                p.subscribe("t", 1, "thiago", "plan")
            with pytest.raises(TooManyStreamsError):
                p.subscribe("t2", 1, "thiago", "plan")

        asyncio.run(run())


class TestChanges:
    def test_a_write_reaches_every_stream_marked_mine_for_the_writer(self):
        async def run():
            p = PresenceService()
            thiago = p.subscribe("t", 1, "thiago", "plan")
            barbara = p.subscribe("t", 2, "barbara", "plan")
            await _drain(thiago)
            await _drain(barbara)
            p.bump("t", 2, "barbara")
            assert await _drain(thiago) == [
                {"type": "change", "revision": 1, "by": "barbara", "mine": False}
            ]
            assert (await _drain(barbara))[0]["mine"] is True

        asyncio.run(run())

    def test_a_reconnect_learns_what_someone_else_wrote_meanwhile(self):
        p = PresenceService()
        gen = p.generation
        p.bump("t", 2, "barbara")  # 1
        p.bump("t", 1, "thiago")  # 2
        assert p.changed_by_others("t", 1, f"{gen}:0") == (True, "barbara")
        assert p.changed_by_others("t", 1, f"{gen}:1") == (False, None)
        assert p.changed_by_others("t", 2, f"{gen}:1") == (True, "thiago")
        assert p.changed_by_others("t", 1, f"{gen}:2") == (False, None)
        assert p.changed_by_others("t", 1, None) == (False, None)

    def test_an_id_it_cannot_answer_for_counts_as_changed(self):
        p = PresenceService()
        assert p.changed_by_others("t", 1, "other-process:0") == (True, None)
        assert p.changed_by_others("t", 1, f"{p.generation}:5") == (True, None)
        assert p.changed_by_others("t", 1, "garbage") == (True, None)
        assert p.changed_by_others("t", 1, f"{p.generation}:\u00b2") == (True, None)
        for _ in range(HISTORY + 5):
            p.bump("t", 1, "thiago")
        assert p.changed_by_others("t", 1, f"{p.generation}:1") == (True, None)
        assert p.changed_by_others("t", 1, f"{p.generation}:{HISTORY}") == (False, None)


class TestOrder:
    def test_writes_from_two_threads_reach_a_stream_in_revision_order(self):
        import threading

        async def run():
            p = PresenceService()
            sub = p.subscribe("t", 9, "watcher", "plan")
            await _drain(sub)

            def writer(uid):
                for _ in range(200):
                    p.bump("t", uid, f"u{uid}")

            threads = [threading.Thread(target=writer, args=(u,)) for u in (1, 2)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()
            await asyncio.sleep(0.05)
            revisions = [e["revision"] for e in await _drain(sub)]
            assert revisions == sorted(revisions) == list(range(1, 401))

        asyncio.run(run())
