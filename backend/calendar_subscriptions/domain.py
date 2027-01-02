from dataclasses import dataclass, field

FILTERS = (
    "flights",
    "stays",
    "stay_banners",
    "segments",
    "car_rentals",
    "booked_items",
    "completed_items",
    "trip_overview",
)
LEGACY_FILTERS = {"plan_items": ("booked_items", "completed_items")}
DEFAULT_FILTERS = tuple(event_filter for event_filter in FILTERS if event_filter != "stay_banners")


def normalize_filters(value) -> tuple[str, ...]:
    supplied = tuple(value)
    expanded = []
    for event_filter in supplied:
        if event_filter in LEGACY_FILTERS:
            expanded.extend(LEGACY_FILTERS[event_filter])
        elif event_filter in FILTERS:
            expanded.append(event_filter)
        else:
            raise ValueError("Unknown event filter")
    if len(set(expanded)) != len(expanded):
        raise ValueError("Event filters must be unique")
    expanded_set = set(expanded)
    return tuple(event_filter for event_filter in FILTERS if event_filter in expanded_set)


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
