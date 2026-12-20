"""Sign-in through an OpenID Connect provider (Pocket ID, Authelia, Authentik...).

Authorization code flow with PKCE, a confidential client. The identity comes
from the provider's userinfo endpoint, called with the access token the token
endpoint handed us over TLS, so no ID token signature needs checking here.

Nobody gets in on the provider's word alone: the identity (`sub`) must belong
to an account. It gets linked in one of three ways —
  1. from Settings while signed in (`purpose = "link"`);
  2. the first time, by username, with OIDC_LINK_BY_USERNAME (see config.py);
  3. by a new account, when the admin turned on "create an account at the
     first sign-in" (global setting `oidc_auto_signup`, never on a demo).

The installed app (iOS standalone PWA) is the awkward case: it opens the
provider in a Safari view with a cookie jar of its own, so the callback lands
somewhere the app's cookies are not. That flow is a *handoff*: the app keeps a
signed cookie naming its flow and polls; the callback, finding no such cookie,
asks the person to confirm the code the app shows, and the app's next poll
collects the session. The confirmation is what stops someone sending a victim a
sign-in link they started themselves and collecting the victim's session.
"""

import base64
import hashlib
import hmac
import logging
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

import httpx
from itsdangerous import BadSignature, URLSafeTimedSerializer

from ..database import db_conn, db_write, get_global_setting, set_global_setting
from ..utils.text import normalize_username

logger = logging.getLogger(__name__)

FLOW_TTL_SECONDS = 10 * 60
_DISCOVERY_TTL_SECONDS = 60 * 60
_HTTP_TIMEOUT = 10.0
# bcrypt never produces this, so a password sign-in to an account made through
# the provider always fails, whatever is typed.
UNUSABLE_PASSWORD = "!"


class OidcError(Exception):
    """A sign-in that cannot go on. `code` is what the frontend shows a message for."""

    def __init__(self, code: str, status_code: int = 400):
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        # "login" or "link": where the frontend shows the message.
        self.purpose = "login"


# -- Provider ---------------------------------------------------------------


class OidcProvider:
    """The provider's endpoints, from its discovery document (cached an hour)."""

    def __init__(self) -> None:
        self._discovery: dict | None = None
        self._discovered_at = 0.0

    def _settings(self):
        from ..config import settings

        return settings

    def discovery(self) -> dict:
        now = time.monotonic()
        if self._discovery is None or now - self._discovered_at > _DISCOVERY_TTL_SECONDS:
            url = f"{self._settings().OIDC_ISSUER}/.well-known/openid-configuration"
            try:
                response = httpx.get(url, timeout=_HTTP_TIMEOUT)
                response.raise_for_status()
                document = response.json()
            except (httpx.HTTPError, ValueError) as e:
                raise OidcError("provider_unavailable", 502) from e
            for key in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
                if not isinstance(document.get(key), str):
                    raise OidcError("provider_unavailable", 502)
            self._discovery = document
            self._discovered_at = now
        return self._discovery

    def authorization_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        settings = self._settings()
        params = {
            "response_type": "code",
            "client_id": settings.OIDC_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "scope": settings.OIDC_SCOPES,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        # An endpoint may carry a query of its own (RFC 6749 §3.1): keep it.
        endpoint = urlsplit(self.discovery()["authorization_endpoint"])
        existing = [(k, v) for k, v in parse_qsl(endpoint.query) if k not in params]
        query = urlencode(existing + list(params.items()))
        return urlunsplit(endpoint._replace(query=query))

    def fetch_identity(self, code: str, code_verifier: str, redirect_uri: str) -> dict:
        """Trade the code for tokens, then ask who they belong to."""
        settings = self._settings()
        endpoints = self.discovery()
        try:
            token_response = httpx.post(
                endpoints["token_endpoint"],
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "code_verifier": code_verifier,
                },
                headers={
                    "Authorization": _basic_auth(
                        settings.OIDC_CLIENT_ID, settings.OIDC_CLIENT_SECRET
                    )
                },
                timeout=_HTTP_TIMEOUT,
            )
            token_response.raise_for_status()
            access_token = token_response.json().get("access_token")
            if not access_token:
                raise OidcError("provider_error", 502)
            userinfo_response = httpx.get(
                endpoints["userinfo_endpoint"],
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=_HTTP_TIMEOUT,
            )
            userinfo_response.raise_for_status()
            claims = userinfo_response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise OidcError("provider_error", 502) from e
        if not isinstance(claims, dict) or not claims.get("sub"):
            raise OidcError("provider_error", 502)
        return claims


oidc_provider = OidcProvider()


def _basic_auth(client_id: str, client_secret: str) -> str:
    """Client credentials for the token endpoint: each form-urlencoded before
    they are joined (RFC 6749 §2.3.1), so a secret with `+`, `%` or `:` reaches
    the provider as it is."""
    pair = f"{quote_plus(client_id)}:{quote_plus(client_secret)}"
    return "Basic " + base64.b64encode(pair.encode()).decode()


# -- Storage ----------------------------------------------------------------


@dataclass
class PendingLogin:
    state: str
    code_verifier: str
    issuer: str  # the provider the flow left for
    purpose: str  # "login" | "link"
    link_user_id: int | None
    handoff: bool
    confirm_code: str | None
    # Handed only to the provider window that came back (the confirmation
    # page's form): the app that started the flow never sees it, so it cannot
    # confirm someone else's sign-in by itself.
    confirm_token: str | None
    status: str  # "pending" | "awaiting_confirm" | "confirmed" | "failed"
    subject: str | None
    preferred_username: str | None
    error: str | None
    created_at: datetime


class OidcRepository:
    def create_login(self, login: PendingLogin) -> None:
        with db_write() as conn:
            cutoff = (datetime.now(UTC) - timedelta(seconds=FLOW_TTL_SECONDS)).isoformat()
            conn.execute("DELETE FROM oidc_logins WHERE created_at < ?", (cutoff,))
            conn.execute(
                """INSERT INTO oidc_logins (state, code_verifier, issuer, purpose, link_user_id,
                   handoff, confirm_code, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    login.state,
                    login.code_verifier,
                    login.issuer,
                    login.purpose,
                    login.link_user_id,
                    1 if login.handoff else 0,
                    login.confirm_code,
                    login.status,
                    login.created_at.isoformat(),
                ),
            )

    def get_login(self, state: str) -> PendingLogin | None:
        with db_conn() as conn:
            row = conn.execute("SELECT * FROM oidc_logins WHERE state = ?", (state,)).fetchone()
        if row is None:
            return None
        created_at = datetime.fromisoformat(row["created_at"])
        if datetime.now(UTC) - created_at > timedelta(seconds=FLOW_TTL_SECONDS):
            self.delete_login(state)
            return None
        return PendingLogin(
            state=row["state"],
            code_verifier=row["code_verifier"],
            issuer=row["issuer"],
            purpose=row["purpose"],
            link_user_id=row["link_user_id"],
            handoff=bool(row["handoff"]),
            confirm_code=row["confirm_code"],
            confirm_token=row["confirm_token"],
            status=row["status"],
            subject=row["subject"],
            preferred_username=row["preferred_username"],
            error=row["error"],
            created_at=created_at,
        )

    def record_identity(
        self, state: str, subject: str, preferred_username: str | None, confirm_token: str
    ) -> None:
        with db_write() as conn:
            conn.execute(
                """UPDATE oidc_logins SET status = 'awaiting_confirm', subject = ?,
                   preferred_username = ?, confirm_token = ? WHERE state = ?""",
                (subject, preferred_username, confirm_token, state),
            )

    def set_status(self, state: str, status: str, error: str | None = None) -> None:
        with db_write() as conn:
            conn.execute(
                "UPDATE oidc_logins SET status = ?, error = ? WHERE state = ?",
                (status, error, state),
            )

    def delete_login(self, state: str) -> None:
        with db_write() as conn:
            conn.execute("DELETE FROM oidc_logins WHERE state = ?", (state,))

    # Users

    def user_id_by_subject(self, issuer: str, subject: str) -> int | None:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT id FROM users WHERE oidc_issuer = ? AND oidc_subject = ?",
                (issuer, subject),
            ).fetchone()
        return row["id"] if row else None

    def unlinked_user_id_by_username(self, issuer: str, username: str) -> int | None:
        """An account with this username not linked to this provider yet (a
        link to a former provider counts as none)."""
        with db_conn() as conn:
            row = conn.execute(
                """SELECT id FROM users WHERE LOWER(username) = ?
                   AND (oidc_subject IS NULL OR oidc_issuer IS NOT ?)""",
                (normalize_username(username), issuer),
            ).fetchone()
        return row["id"] if row else None

    def username_taken(self, username: str) -> bool:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM users WHERE LOWER(username) = ?", (normalize_username(username),)
            ).fetchone()
        return row is not None

    def set_subject(self, user_id: int, issuer: str | None, subject: str | None) -> None:
        with db_write() as conn:
            conn.execute(
                "UPDATE users SET oidc_issuer = ?, oidc_subject = ? WHERE id = ?",
                (issuer if subject else None, subject, user_id),
            )

    def is_linked(self, user_id: int, issuer: str) -> bool:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT oidc_issuer, oidc_subject FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        return bool(row and row["oidc_subject"] and row["oidc_issuer"] == issuer)

    def has_password(self, user_id: int) -> bool:
        with db_conn() as conn:
            row = conn.execute(
                "SELECT password_hash FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        return bool(row and row["password_hash"] and row["password_hash"] != UNUSABLE_PASSWORD)

    def create_user(self, username: str, issuer: str, subject: str) -> int:
        with db_write() as conn:
            cursor = conn.execute(
                """INSERT INTO users (username, password_hash, is_admin, oidc_issuer, oidc_subject)
                   VALUES (?, ?, 0, ?, ?)""",
                (username, UNUSABLE_PASSWORD, issuer, subject),
            )
            user_id = cursor.lastrowid
        assert user_id is not None
        return user_id


# -- Use cases --------------------------------------------------------------


@dataclass
class StartResult:
    authorization_url: str
    flow_token: str
    confirm_code: str | None


@dataclass
class CallbackResult:
    """What the callback request should do next.

    `user_id` set: sign this browser in (or, for a link, the link is done).
    `confirm_code` set: show the handoff confirmation page.
    """

    purpose: str
    user_id: int | None = None
    confirm_code: str | None = None
    state: str | None = None
    confirm_token: str | None = None


@dataclass
class PollResult:
    status: str  # "pending" | "done"
    purpose: str
    user_id: int | None = None


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def _flow_serializer() -> URLSafeTimedSerializer:
    from .session import _get_serializer

    return URLSafeTimedSerializer(_get_serializer().secret_key, salt="oidc_flow")


class OidcService:
    def __init__(
        self, repository: OidcRepository | None = None, provider: OidcProvider | None = None
    ):
        self._repository = repository or OidcRepository()
        self._provider = provider or oidc_provider

    # Configuration

    @staticmethod
    def enabled() -> bool:
        from ..config import settings

        return settings.oidc_enabled

    @staticmethod
    def issuer() -> str:
        from ..config import settings

        return settings.OIDC_ISSUER

    def _require_enabled(self) -> None:
        # Checked at every step, not only at start: a flow begun before a
        # restart that turned the feature off (or on DEMO_MODE) must not finish.
        if not self.enabled():
            raise OidcError("disabled", 404)

    def _live_login(self, state: str | None) -> PendingLogin | None:
        """The flow for this state, if it is still current: one begun with a
        former provider is dropped."""
        login = self._repository.get_login(state) if state else None
        if login is not None and login.issuer != self.issuer():
            self._repository.delete_login(login.state)
            return None
        return login

    @staticmethod
    def auto_signup() -> bool:
        from ..config import settings

        if settings.DEMO_MODE:
            return False
        return get_global_setting("oidc_auto_signup", "false") == "true"

    @staticmethod
    def set_auto_signup(value: bool) -> None:
        set_global_setting("oidc_auto_signup", "true" if value else "false")

    def is_linked(self, user_id: int) -> bool:
        return self._repository.is_linked(user_id, self.issuer())

    # Flow cookie

    @staticmethod
    def flow_state_from_token(token: str | None) -> str | None:
        if not token:
            return None
        try:
            return _flow_serializer().loads(token, max_age=FLOW_TTL_SECONDS)
        except BadSignature:
            return None

    # Start

    def start(
        self, purpose: str, handoff: bool, redirect_uri: str, user_id: int | None = None
    ) -> StartResult:
        self._require_enabled()
        if purpose not in ("login", "link"):
            raise OidcError("invalid_request", 400)
        if purpose == "link" and user_id is None:
            raise OidcError("not_signed_in", 401)
        state = secrets.token_urlsafe(32)
        verifier, challenge = _pkce_pair()
        confirm_code = f"{secrets.randbelow(10000):04d}" if handoff else None
        authorization_url = self._provider.authorization_url(state, challenge, redirect_uri)
        self._repository.create_login(
            PendingLogin(
                state=state,
                code_verifier=verifier,
                issuer=self.issuer(),
                purpose=purpose,
                link_user_id=user_id if purpose == "link" else None,
                handoff=handoff,
                confirm_code=confirm_code,
                confirm_token=None,
                status="pending",
                subject=None,
                preferred_username=None,
                error=None,
                created_at=datetime.now(UTC),
            )
        )
        return StartResult(
            authorization_url=authorization_url,
            flow_token=_flow_serializer().dumps(state),
            confirm_code=confirm_code,
        )

    # Callback

    def callback(
        self,
        state: str | None,
        code: str | None,
        provider_error: str | None,
        flow_state: str | None,
        redirect_uri: str,
    ) -> CallbackResult:
        self._require_enabled()
        login = self._live_login(state)
        if login is None or login.status != "pending":
            raise OidcError("expired")
        same_browser = flow_state == login.state
        if not same_browser and not login.handoff:
            # The browser that came back is not the one that left, and the
            # flow was not started by the installed app: nothing to hand to.
            self._repository.delete_login(login.state)
            raise OidcError("expired")
        try:
            if provider_error or not code:
                raise OidcError(
                    "cancelled" if provider_error == "access_denied" else "provider_error"
                )
            claims = self._provider.fetch_identity(code, login.code_verifier, redirect_uri)
        except OidcError as e:
            if same_browser:
                self._repository.delete_login(login.state)
            else:
                self._repository.set_status(login.state, "failed", e.code)
            e.purpose = login.purpose
            raise
        subject = str(claims["sub"])
        preferred = claims.get("preferred_username")
        preferred = preferred if isinstance(preferred, str) else None
        email_claim = claims.get("email")

        if same_browser:
            self._repository.delete_login(login.state)
            user_id = self._resolve(login, subject, preferred)
            self._fill_mail_addresses(
                user_id, email_claim if isinstance(email_claim, str) else None
            )
            return CallbackResult(purpose=login.purpose, user_id=user_id)

        confirm_token = secrets.token_urlsafe(32)
        self._repository.record_identity(login.state, subject, preferred, confirm_token)
        return CallbackResult(
            purpose=login.purpose,
            confirm_code=login.confirm_code,
            state=login.state,
            confirm_token=confirm_token,
        )

    def confirm(self, state: str, confirm_token: str) -> None:
        self._require_enabled()
        login = self._live_login(state)
        if (
            login is None
            or login.status != "awaiting_confirm"
            or not login.confirm_token
            or not hmac.compare_digest(login.confirm_token, confirm_token)
        ):
            raise OidcError("expired")
        self._repository.set_status(state, "confirmed")

    # Poll (the installed app)

    def poll(self, flow_state: str | None) -> PollResult:
        self._require_enabled()
        login = self._live_login(flow_state)
        if login is None:
            raise OidcError("expired", 410)
        if login.status == "failed":
            self._repository.delete_login(login.state)
            error = OidcError(login.error or "provider_error")
            error.purpose = login.purpose
            raise error
        if login.status != "confirmed":
            return PollResult(status="pending", purpose=login.purpose)
        self._repository.delete_login(login.state)
        assert login.subject is not None
        user_id = self._resolve(login, login.subject, login.preferred_username)
        # The e-mail claim is not kept between the provider window and the app:
        # the recipient address is filled now, the sender at a browser sign-in.
        self._fill_mail_addresses(user_id, None)
        return PollResult(status="done", purpose=login.purpose, user_id=user_id)

    @staticmethod
    def _fill_mail_addresses(user_id: int, email_address: str | None) -> None:
        """Mail routing (sync/mail_routing.py) on: give the account its address
        and allowed sender where still empty. Never fails a sign-in."""
        try:
            from ..sync.mail_routing import fill_user_addresses

            fill_user_addresses(user_id, email_address)
        except Exception:
            logger.warning(
                "OIDC: could not fill mail addresses for user %d", user_id, exc_info=True
            )

    # Account resolution

    def _resolve(self, login: PendingLogin, subject: str, preferred: str | None) -> int:
        from ..config import settings
        from .audit_log import audit

        issuer = login.issuer
        try:
            owner = self._repository.user_id_by_subject(issuer, subject)
            if login.purpose == "link":
                assert login.link_user_id is not None
                if owner is not None and owner != login.link_user_id:
                    raise OidcError("already_linked", 409)
                self._repository.set_subject(login.link_user_id, issuer, subject)
                audit("oidc_linked", user_id=login.link_user_id)
                return login.link_user_id

            if owner is not None:
                return owner

            if settings.OIDC_LINK_BY_USERNAME and preferred:
                user_id = self._repository.unlinked_user_id_by_username(issuer, preferred)
                if user_id is not None:
                    self._repository.set_subject(user_id, issuer, subject)
                    audit("oidc_linked", user_id=user_id, by="username")
                    return user_id

            if self.auto_signup():
                username = normalize_username(preferred or "")
                if len(username) < 4 or self._repository.username_taken(username):
                    raise OidcError("signup_failed", 409)
                try:
                    user_id = self._repository.create_user(username, issuer, subject)
                except sqlite3.IntegrityError:
                    # Another first sign-in took the name between the check
                    # and the insert.
                    raise OidcError("signup_failed", 409)
                audit("oidc_signup", user_id=user_id, username=username)
                return user_id

            raise OidcError("not_linked", 403)
        except OidcError as e:
            e.purpose = login.purpose
            raise

    # Unlink

    def unlink(self, user_id: int) -> None:
        self._require_enabled()
        if not self._repository.has_password(user_id):
            # An account made through the provider has no password to fall
            # back on; unlinking it would lock its owner out for good.
            raise OidcError("no_password", 409)
        self._repository.set_subject(user_id, None, None)
        from .audit_log import audit

        audit("oidc_unlinked", user_id=user_id)


oidc_service = OidcService()
