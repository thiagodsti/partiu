from typing import Literal

from pydantic import BaseModel, Field


class HeartbeatDTO(BaseModel):
    # One id per open page, so a second tab does not replace the first.
    tab: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    page: Literal["trip", "plan", "today"]
    # The revision this page last read; null on its first heartbeat.
    since: int | None = Field(default=None, ge=0)
    # The server process `since` came from (see PresenceService.generation).
    generation: str | None = Field(default=None, max_length=32)


class ViewerDTO(BaseModel):
    user_id: int
    username: str
    page: str


class PresenceDTO(BaseModel):
    viewers: list[ViewerDTO]
    revision: int
    generation: str
    # Someone else wrote after `since`: re-read. `changed_by` names the latest
    # of them when known.
    changed_by_others: bool
    changed_by: str | None
    heartbeat_seconds: int
