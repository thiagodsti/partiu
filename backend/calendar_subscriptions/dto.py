from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Scope = Literal["all", "owned", "shared", "trip"]
EventFilter = Literal[
    "flights",
    "stays",
    "stay_banners",
    "segments",
    "car_rentals",
    "booked_items",
    "completed_items",
    "plan_items",
    "trip_overview",
]


class CreateSubscription(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scope: Scope
    trip_id: str | None = None
    event_filters: list[EventFilter] | None = None


class UpdateSubscription(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    scope: Scope | None = None
    trip_id: str | None = None
    event_filters: list[EventFilter] | None = None


class SubscriptionResponse(BaseModel):
    id: int
    name: str
    scope: Scope
    trip_id: str | None
    event_filters: list[str]
    created_at: datetime
    updated_at: datetime


class CreatedResponse(SubscriptionResponse):
    feed_path: str
