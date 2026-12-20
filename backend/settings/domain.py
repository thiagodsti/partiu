"""Domain objects for the app-settings feature (per-user + admin-only global config)."""

from dataclasses import dataclass


@dataclass
class UserSettings:
    gmail_address: str
    gmail_app_password_set: bool
    imap_host: str
    imap_port: int
    sync_interval_minutes: int
    first_sync_days: int
    smtp_server_enabled: bool
    smtp_domain: str
    smtp_recipient_address: str
    smtp_allowed_senders: str
    immich_url: str
    immich_api_key_set: bool
    default_currency: str
    smtp_server_port: int | None  # admin only; None for non-admins
    # Admin only (None for others): make an account at the first sign-in through
    # the OpenID Connect provider. Always false on a demo.
    oidc_auto_signup: bool | None = None
    # Admin only (None for others): this user's IMAP mailbox is the collector
    # whose mail is routed to users by recipient (sync/mail_routing.py).
    mail_route_by_recipient: bool | None = None
    # Everyone: some mailbox routes by recipient, so this user's address and
    # allowed senders matter even with the SMTP server off.
    mail_routing: bool = False
