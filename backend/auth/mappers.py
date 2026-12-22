"""Conversions between SQL rows, domain objects and DTOs."""

import sqlite3

from .domain import UserSummary
from .dto import MeResponseDTO, UserResponseDTO


def row_to_user_summary(row: sqlite3.Row) -> UserSummary:
    return UserSummary(
        id=row["id"],
        username=row["username"],
        is_admin=bool(row["is_admin"]),
        smtp_recipient_address=row["smtp_recipient_address"],
        totp_enabled=bool(row["totp_enabled"]),
        locale=row["locale"] or "en",
        accent=row["accent"] or "sky",
        display_name=row["display_name"] if "display_name" in row.keys() else None,
        avatar_version=row["avatar_version"] if "avatar_version" in row.keys() else None,
        theme=row["theme"] if "theme" in row.keys() else None,
    )


def user_summary_to_dto(user: UserSummary) -> UserResponseDTO:
    return UserResponseDTO(
        id=user.id,
        username=user.username,
        is_admin=user.is_admin,
        smtp_recipient_address=user.smtp_recipient_address,
        totp_enabled=user.totp_enabled,
        locale=user.locale,
        accent=user.accent,
        display_name=user.display_name,
        avatar_version=user.avatar_version,
        theme=user.theme,
    )


def user_summary_to_me_dto(
    user: UserSummary,
    announcement: str,
    carto_api_key: str = "",
    demo: bool = False,
    oidc_linked: bool = False,
    routing: bool = False,
    weather: bool = False,
) -> MeResponseDTO:
    return MeResponseDTO(
        id=user.id,
        username=user.username,
        is_admin=user.is_admin,
        smtp_recipient_address=user.smtp_recipient_address,
        totp_enabled=user.totp_enabled,
        locale=user.locale,
        accent=user.accent,
        display_name=user.display_name,
        avatar_version=user.avatar_version,
        theme=user.theme,
        announcement=announcement,
        carto_api_key=carto_api_key,
        demo=demo,
        oidc_linked=oidc_linked,
        routing=routing,
        weather=weather,
    )
