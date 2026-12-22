"""Request/response DTOs for the auth HTTP API (routes.py)."""

from pydantic import BaseModel


class SetupRequestDTO(BaseModel):
    username: str
    password: str
    smtp_recipient_address: str | None = None


class LoginRequestDTO(BaseModel):
    username: str
    password: str


class ChangePasswordRequestDTO(BaseModel):
    current_password: str
    new_password: str
    totp_code: str | None = None


class TwoFAVerifyRequestDTO(BaseModel):
    code: str


class TwoFAEnableRequestDTO(BaseModel):
    code: str


class TwoFADisableRequestDTO(BaseModel):
    code: str | None = None
    password: str | None = None


class UpdateMeRequestDTO(BaseModel):
    locale: str | None = None
    accent: str | None = None
    theme: str | None = None


class UserResponseDTO(BaseModel):
    id: int
    username: str
    is_admin: bool
    smtp_recipient_address: str | None
    totp_enabled: bool
    locale: str
    # Per-user display preferences live here rather than in the browser, so the
    # app looks the same on a phone and a laptop. The light/dark theme stays in
    # localStorage on purpose — that one is genuinely about the device.
    accent: str
    # The profile (migration 0048): the name others see, and the photo's
    # version for /api/users/{id}/avatar?v=… (null: no photo).
    display_name: str | None = None
    avatar_version: str | None = None
    # Light/dark, on the account like the language (migration 0049): 'system'
    # follows the device. Null: never chosen — the page keeps its own.
    theme: str | None = None


class MeResponseDTO(UserResponseDTO):
    announcement: str = ""
    # Server-side runtime config the frontend needs; not a user attribute, but
    # /auth/me is the one response the SPA already fetches at boot, and the
    # Docker image is built before the deployer's key exists, so it cannot be
    # baked in at build time.
    carto_api_key: str = ""
    # True on a demo instance. The frontend uses it to keep the announcement
    # banner permanent and undismissable there — everyone shares one account,
    # which is a standing fact about the install rather than a notice.
    demo: bool = False
    # Whether this account is linked to the OpenID Connect provider (Settings
    # shows "connect" or "disconnect"); false whenever sign-in through it is off.
    oidc_linked: bool = False
    # A router is configured (ROUTING_URL): the Today map asks for the way
    # between its places instead of drawing straight lines.
    routing: bool = False
    # A forecast service is configured (WEATHER_URL): the Today screen shows
    # today's and tomorrow's weather where the traveller sleeps.
    weather: bool = False


class PublicConfigDTO(BaseModel):
    """What the login page needs before anyone has signed in.

    /auth/me cannot carry this: it 401s in exactly the state the login page is
    rendered in. Everything here is public by construction, so nothing that is
    not meant for an anonymous visitor may be added.
    """

    demo: bool = False
    demo_username: str = ""
    demo_password: str = ""
    # Sign-in through an OpenID Connect provider: whether to offer it, and the
    # name on its button. Both say nothing a visitor could not see anyway.
    oidc_enabled: bool = False
    oidc_provider_name: str = ""
    # Whether the username and password form works for this visitor (it can
    # depend on where they connect from: backend/auth/password_login.py).
    password_login: bool = True


class RequiresTwoFADTO(BaseModel):
    requires_2fa: bool = True


class TwoFASetupResponseDTO(BaseModel):
    secret: str
    uri: str


class OkDTO(BaseModel):
    ok: bool
