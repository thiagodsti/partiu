from dataclasses import dataclass, field


@dataclass(frozen=True)
class CalendarSubscription:
    id: int
    user_id: int
    name: str
    token_hash: str = field(repr=False)
    scope: str
    trip_id: str | None
    event_filters: tuple[str, ...]
    created_at: str
    updated_at: str
