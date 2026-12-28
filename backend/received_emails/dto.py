"""Response models for the received emails API (routes.py)."""

from pydantic import BaseModel, Field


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


class MessageIdsDTO(BaseModel):
    # The mails on screen: /seen and /dismiss act on these only, never on mail
    # that arrived since or did not fit in the list.
    message_ids: list[str] = Field(min_length=1, max_length=100)


class CountDTO(BaseModel):
    count: int
