from pydantic import BaseModel


class UpdateProfileRequestDTO(BaseModel):
    # "" or null clears it: people see the username again.
    display_name: str | None = None


class ProfileResponseDTO(BaseModel):
    display_name: str | None
    avatar_version: str | None
