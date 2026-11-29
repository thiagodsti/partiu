"""PresenceService: who is here, per person, and for how long."""

from backend.presence.service import PRESENT_FOR, PresenceService


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestPresence:
    def test_others_are_listed_and_you_are_not(self):
        p = PresenceService()
        p.beat("t", 1, "thiago", "a", "plan")
        p.beat("t", 2, "barbara", "b", "trip")
        assert p.others("t", 1) == [{"user_id": 2, "username": "barbara", "page": "trip"}]
        assert p.others("t", 2) == [{"user_id": 1, "username": "thiago", "page": "plan"}]

    def test_two_tabs_are_one_person_on_their_latest_page(self):
        clock = _Clock()
        p = PresenceService(clock)
        p.beat("t", 2, "barbara", "phone", "today")
        clock.now += 1
        p.beat("t", 2, "barbara", "laptop", "plan")
        assert p.others("t", 1) == [{"user_id": 2, "username": "barbara", "page": "plan"}]
        p.leave("t", 2, "laptop")
        assert p.others("t", 1)[0]["page"] == "today"

    def test_a_silent_viewer_goes_away(self):
        clock = _Clock()
        p = PresenceService(clock)
        p.beat("t", 2, "barbara", "b", "plan")
        clock.now += PRESENT_FOR + 1
        assert p.others("t", 1) == []

    def test_trips_are_separate(self):
        p = PresenceService()
        p.beat("t1", 2, "barbara", "b", "plan")
        assert p.others("t2", 1) == []


class TestRevision:
    def test_starts_at_zero_and_counts_with_the_author(self):
        p = PresenceService()
        assert p.revision("t").number == 0
        p.bump("t", 2, "barbara")
        p.bump("t", 1, "thiago")
        rev = p.revision("t")
        assert (rev.number, rev.by_user_id, rev.by_username) == (2, 1, "thiago")
        assert p.revision("other").number == 0

    def test_a_change_by_someone_else_is_not_hidden_by_your_own_after_it(self):
        p = PresenceService()
        p.bump("t", 2, "barbara")  # 1
        p.bump("t", 1, "thiago")  # 2
        assert p.changed_by_others("t", 1, since=0) == (True, "barbara")
        assert p.changed_by_others("t", 1, since=1) == (False, None)
        assert p.changed_by_others("t", 2, since=1) == (True, "thiago")
        assert p.changed_by_others("t", 1, since=2) == (False, None)
        assert p.changed_by_others("t", 1, since=None) == (False, None)

    def test_a_since_it_cannot_answer_for_counts_as_changed(self):
        from backend.presence.service import HISTORY

        p = PresenceService()
        # Ahead of the counter: the server restarted.
        assert p.changed_by_others("t", 1, since=5) == (True, None)
        for _ in range(HISTORY + 5):
            p.bump("t", 1, "thiago")
        # Older than the history: unknown, so changed.
        assert p.changed_by_others("t", 1, since=1) == (True, None)
        assert p.changed_by_others("t", 1, since=HISTORY) == (False, None)

    def test_a_revision_from_before_a_restart_counts_as_changed(self):
        before = PresenceService()
        before.bump("t", 2, "barbara")
        old_generation = before.generation
        after = PresenceService()  # the process restarted
        after.bump("t", 1, "thiago")  # the counter is at 1 again
        assert after.changed_by_others("t", 1, since=1, generation=old_generation) == (True, None)
        assert after.changed_by_others("t", 1, since=1, generation=after.generation) == (
            False,
            None,
        )
