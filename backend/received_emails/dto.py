"""Response models for the received emails API (routes.py)."""

from pydantic import BaseModel


class ReceivedEmailDTO(BaseModel):
    message_id: str
    subject: str | None
    sender: str | None
    email_date: str | None
    received_at: str
    # imported | review | nothing | error
    outcome: str
    # incomplete_legs | airline_no_itinerary | no_booking (see service.py)
    reason: str | None
    detail: str | None
    trip_id: str | None
    trip_name: str | None
    seen: bool


class ReceivedEmailListDTO(BaseModel):
    items: list[ReceivedEmailDTO]
    # The address to forward bookings to, when one works (else null).
    forward_address: str | None


class DismissDTO(BaseModel):
    # One mail's Message-ID; null removes every mail on the list.
    message_id: str | None = None


class CountDTO(BaseModel):
    count: int
