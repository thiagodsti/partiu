"""Tests for /api/auth/oidc: sign-in through an OpenID Connect provider.

The provider is never reached: its discovery document and the code-for-identity
exchange are patched, so these exercise everything on Partiu's side — the flow
cookie, PKCE, account linking, sign-up, the installed app's handoff.
"""

import base64
import hashlib
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

ISSUER = "https://id.example.com"


@pytest.fixture
def oidc(monkeypatch, test_db):
    import backend.config as cfg
    from backend.auth.oidc import OidcError, oidc_provider

    s = cfg.settings
    monkeypatch.setattr(s, "OIDC_ISSUER", ISSUER)
    monkeypatch.setattr(s, "OIDC_CLIENT_ID", "partiu")
    monkeypatch.setattr(s, "OIDC_CLIENT_SECRET", "s3cret")
    monkeypatch.setattr(s, "OIDC_PROVIDER_NAME", "Pocket ID")
    monkeypatch.setattr(s, "OIDC_REDIRECT_URI", "")
    monkeypatch.setattr(s, "OIDC_LINK_BY_USERNAME", False)
    monkeypatch.setattr(s, "OIDC_SCOPES", "openid profile email")
    monkeypatch.setattr(s, "DEMO_MODE", False)
    monkeypatch.setattr(
        oidc_provider,
        "discovery",
        lambda: {
            "authorization_endpoint": f"{ISSUER}/authorize",
            "token_endpoint": f"{ISSUER}/token",
            "userinfo_endpoint": f"{ISSUER}/userinfo",
        },
    )
    state = SimpleNamespace(
        settings=s, identity={"sub": "sub-1", "preferred_username": "admin"}, calls=[]
    )

    def fetch_identity(code, code_verifier, redirect_uri):
        state.calls.append((code, code_verifier, redirect_uri))
        if code == "bad":
            raise OidcError("provider_error", 502)
        return dict(state.identity)

    monkeypatch.setattr(oidc_provider, "fetch_identity", fetch_identity)
    return state


def _start(client, purpose="login", handoff=False):
    r = client.post("/api/auth/oidc/start", json={"purpose": purpose, "handoff": handoff})
    assert r.status_code == 200, r.text
    url = r.json()["authorization_url"]
    query = parse_qs(urlparse(url).query)
    return query, r.json()


def _callback(client, state, code="code-1", **extra):
    params = {"state": state, "code": code, **extra}
    return client.get("/api/auth/oidc/callback", params=params, follow_redirects=False)


def _confirm_token(page) -> str:
    match = re.search(r'name="token" value="([^"]+)"', page.text)
    assert match, "the confirmation page carries no token"
    return match.group(1)


def _new_client(api_app):
    from fastapi.testclient import TestClient

    return TestClient(api_app, base_url="https://testserver")


def _signed_out(client):
    client.cookies.clear()
    return client


def _link_admin(auth_client):
    query, _ = _start(auth_client, purpose="link")
    r = _callback(auth_client, query["state"][0])
    assert r.status_code == 303
    assert r.headers["location"] == "/#/settings?oidc=linked"


class TestPublicConfig:
    def test_off_by_default(self, client):
        client.post("/api/auth/setup", json={"username": "admin", "password": "password123"})
        r = client.get("/api/auth/public-config")
        assert r.json()["oidc_enabled"] is False
        assert r.json()["oidc_provider_name"] == ""

    def test_on_with_provider_name(self, client, oidc):
        r = client.get("/api/auth/public-config")
        assert r.json()["oidc_enabled"] is True
        assert r.json()["oidc_provider_name"] == "Pocket ID"

    def test_never_on_a_demo(self, client, oidc):
        oidc.settings.DEMO_MODE = True
        r = client.get("/api/auth/public-config")
        assert r.json()["oidc_enabled"] is False
        assert r.json()["demo"] is True


class TestStart:
    def test_disabled_is_404(self, auth_client):
        r = auth_client.post("/api/auth/oidc/start", json={"purpose": "login"})
        assert r.status_code == 404

    def test_authorization_url_uses_pkce_and_callback(self, auth_client, oidc):
        query, body = _start(_signed_out(auth_client))
        assert query["client_id"] == ["partiu"]
        assert query["redirect_uri"] == ["https://testserver/api/auth/oidc/callback"]
        assert query["code_challenge_method"] == ["S256"]
        assert query["scope"] == ["openid profile email"]
        assert body["confirm_code"] is None
        assert "oidc_flow" in auth_client.cookies

        _callback(auth_client, query["state"][0])
        _, verifier, redirect_uri = oidc.calls[0]
        digest = hashlib.sha256(verifier.encode()).digest()
        expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        assert query["code_challenge"] == [expected]
        assert redirect_uri == "https://testserver/api/auth/oidc/callback"

    def test_redirect_uri_can_be_pinned(self, auth_client, oidc):
        oidc.settings.OIDC_REDIRECT_URI = "https://trips.example.com/api/auth/oidc/callback"
        query, _ = _start(auth_client)
        assert query["redirect_uri"] == ["https://trips.example.com/api/auth/oidc/callback"]

    def test_link_needs_a_session(self, client, oidc):
        client.post("/api/auth/setup", json={"username": "admin", "password": "password123"})
        client.cookies.clear()
        r = client.post("/api/auth/oidc/start", json={"purpose": "link"})
        assert r.status_code == 401


class TestLinkAndLogin:
    def test_link_then_sign_in(self, auth_client, oidc):
        _link_admin(auth_client)
        assert auth_client.get("/api/auth/me").json()["oidc_linked"] is True

        _signed_out(auth_client)
        query, _ = _start(auth_client)
        r = _callback(auth_client, query["state"][0])
        assert r.status_code == 303
        assert r.headers["location"] == "/#/login?oidc=done"
        me = auth_client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["username"] == "admin"

    def test_unknown_identity_is_refused(self, auth_client, oidc):
        query, _ = _start(_signed_out(auth_client))
        r = _callback(auth_client, query["state"][0])
        assert r.headers["location"] == "/#/login?oidc_error=not_linked"
        assert auth_client.get("/api/auth/me").status_code == 401

    def test_identity_of_another_account_cannot_be_linked(self, auth_client, api_app, oidc):
        _link_admin(auth_client)
        auth_client.post(
            "/api/users", json={"username": "barbara", "password": "password123", "is_admin": False}
        )
        other = _new_client(api_app)
        other.post("/api/auth/login", json={"username": "barbara", "password": "password123"})
        query, _ = _start(other, purpose="link")
        r = _callback(other, query["state"][0])
        assert r.headers["location"] == "/#/settings?oidc_error=already_linked"

    def test_link_by_username_when_allowed(self, auth_client, oidc):
        oidc.settings.OIDC_LINK_BY_USERNAME = True
        query, _ = _start(_signed_out(auth_client))
        r = _callback(auth_client, query["state"][0])
        assert r.headers["location"] == "/#/login?oidc=done"
        assert auth_client.get("/api/auth/me").json()["oidc_linked"] is True

        # Linked for good: the flag is not needed any more.
        oidc.settings.OIDC_LINK_BY_USERNAME = False
        query, _ = _start(_signed_out(auth_client))
        assert _callback(auth_client, query["state"][0]).headers["location"] == (
            "/#/login?oidc=done"
        )

    def test_link_by_username_never_takes_a_linked_account(self, auth_client, oidc):
        _link_admin(auth_client)
        oidc.settings.OIDC_LINK_BY_USERNAME = True
        oidc.identity["sub"] = "someone-else"
        query, _ = _start(_signed_out(auth_client))
        r = _callback(auth_client, query["state"][0])
        assert r.headers["location"] == "/#/login?oidc_error=not_linked"

    def test_provider_refusal_and_errors(self, auth_client, oidc):
        query, _ = _start(_signed_out(auth_client))
        r = _callback(auth_client, query["state"][0], code="", error="access_denied")
        assert r.headers["location"] == "/#/login?oidc_error=cancelled"

        query, _ = _start(auth_client)
        r = _callback(auth_client, query["state"][0], code="bad")
        assert r.headers["location"] == "/#/login?oidc_error=provider_error"

    def test_a_state_is_used_once(self, auth_client, oidc):
        _link_admin(auth_client)
        query, _ = _start(_signed_out(auth_client))
        state = query["state"][0]
        assert _callback(auth_client, state).headers["location"] == "/#/login?oidc=done"
        r = _callback(auth_client, state)
        assert r.status_code == 400  # the flow cookie is gone with the flow

    def test_another_browser_cannot_finish_a_browser_flow(self, auth_client, api_app, oidc):
        _link_admin(auth_client)
        query, _ = _start(_signed_out(auth_client))
        stranger = _new_client(api_app)
        r = _callback(stranger, query["state"][0])
        assert r.status_code == 400
        assert "session" not in stranger.cookies


class TestSignup:
    def _enable(self, auth_client):
        r = auth_client.post("/api/settings", json={"oidc_auto_signup": True})
        assert r.status_code == 200, r.text
        assert auth_client.get("/api/settings").json()["oidc_auto_signup"] is True

    def test_off_by_default(self, auth_client, oidc):
        assert auth_client.get("/api/settings").json()["oidc_auto_signup"] is False

    def test_creates_a_plain_account_without_password(self, auth_client, api_app, oidc):
        self._enable(auth_client)
        oidc.identity.update(sub="sub-barbara", preferred_username="Barbara")
        newcomer = _new_client(api_app)
        query, _ = _start(newcomer)
        assert _callback(newcomer, query["state"][0]).headers["location"] == "/#/login?oidc=done"
        me = newcomer.get("/api/auth/me").json()
        assert me["username"] == "barbara"
        assert me["is_admin"] is False

        r = newcomer.post("/api/auth/login", json={"username": "barbara", "password": "!"})
        assert r.status_code == 401
        # Unlinking would leave no way in.
        assert newcomer.post("/api/auth/oidc/unlink").status_code == 409

    def test_mail_routing_fills_the_new_account(self, auth_client, api_app, oidc):
        """With the admin's mailbox routing by recipient, a new account gets its
        address on that domain and the provider's e-mail as allowed sender."""
        self._enable(auth_client)
        r = auth_client.post(
            "/api/settings",
            json={"smtp_recipient_address": "trips@example.com", "mail_route_by_recipient": True},
        )
        assert r.status_code == 200, r.text
        assert auth_client.get("/api/settings").json()["mail_route_by_recipient"] is True
        oidc.identity.update(sub="sub-cleo", preferred_username="Cleo", email="Cleo@Gmail.test")
        newcomer = _new_client(api_app)
        query, _ = _start(newcomer)
        _callback(newcomer, query["state"][0])
        settings = newcomer.get("/api/settings").json()
        assert settings["smtp_recipient_address"] == "cleo@example.com"
        assert settings["smtp_allowed_senders"] == "cleo@gmail.test"
        assert settings["mail_route_by_recipient"] is None  # not an admin

    def test_without_mail_routing_nothing_is_filled(self, auth_client, api_app, oidc):
        self._enable(auth_client)
        oidc.identity.update(sub="sub-dora", preferred_username="dora", email="dora@gmail.test")
        newcomer = _new_client(api_app)
        query, _ = _start(newcomer)
        _callback(newcomer, query["state"][0])
        settings = newcomer.get("/api/settings").json()
        assert settings["smtp_recipient_address"] == ""
        assert settings["smtp_allowed_senders"] == ""

    def test_taken_username_is_refused(self, auth_client, api_app, oidc):
        self._enable(auth_client)
        oidc.identity.update(sub="sub-impostor", preferred_username="admin")
        newcomer = _new_client(api_app)
        query, _ = _start(newcomer)
        r = _callback(newcomer, query["state"][0])
        assert r.headers["location"] == "/#/login?oidc_error=signup_failed"

    def test_refused_on_a_demo(self, auth_client, oidc):
        oidc.settings.DEMO_MODE = True
        r = auth_client.post("/api/settings", json={"oidc_auto_signup": True})
        assert r.status_code == 403

    def test_ignored_on_a_demo_even_if_stored(self, auth_client, oidc):
        from backend.auth.oidc import oidc_service

        self._enable(auth_client)
        oidc.settings.DEMO_MODE = True
        assert oidc_service.auto_signup() is False

    def test_non_admin_cannot_turn_it_on(self, auth_client, api_app, oidc):
        auth_client.post(
            "/api/users", json={"username": "barbara", "password": "password123", "is_admin": False}
        )
        other = _new_client(api_app)
        other.post("/api/auth/login", json={"username": "barbara", "password": "password123"})
        assert other.post("/api/settings", json={"oidc_auto_signup": True}).status_code == 403
        assert other.get("/api/settings").json()["oidc_auto_signup"] is None


class TestHandoff:
    """The installed app: its provider window has cookies of its own."""

    def test_confirm_then_poll_signs_the_app_in(self, auth_client, api_app, oidc):
        _link_admin(auth_client)
        app_client = _signed_out(auth_client)
        query, body = _start(app_client, handoff=True)
        code = body["confirm_code"]
        assert code and len(code) == 4

        assert app_client.post("/api/auth/oidc/poll").status_code == 202

        safari = _new_client(api_app)
        page = _callback(safari, query["state"][0])
        assert page.status_code == 200
        assert code in page.text
        assert "session" not in safari.cookies
        # Not confirmed yet: still waiting.
        assert app_client.post("/api/auth/oidc/poll").status_code == 202

        r = safari.post(
            "/api/auth/oidc/confirm",
            data={"state": query["state"][0], "token": _confirm_token(page)},
        )
        assert r.status_code == 200
        assert "session" not in safari.cookies

        r = app_client.post("/api/auth/oidc/poll")
        assert r.status_code == 200
        assert r.json()["username"] == "admin"
        assert app_client.get("/api/auth/me").status_code == 200
        # Collected once.
        assert app_client.post("/api/auth/oidc/poll").status_code == 410

    def test_same_browser_needs_no_confirmation(self, auth_client, oidc):
        _link_admin(auth_client)
        query, _ = _start(_signed_out(auth_client), handoff=True)
        r = _callback(auth_client, query["state"][0])
        assert r.headers["location"] == "/#/login?oidc=done"

    def test_provider_failure_reaches_the_app(self, auth_client, api_app, oidc):
        app_client = _signed_out(auth_client)
        query, _ = _start(app_client, handoff=True)
        safari = _new_client(api_app)
        assert _callback(safari, query["state"][0], code="bad").status_code == 400
        r = app_client.post("/api/auth/oidc/poll")
        assert r.status_code == 400
        assert r.json()["detail"] == "provider_error"

    def test_unknown_identity_reaches_the_app(self, auth_client, api_app, oidc):
        app_client = _signed_out(auth_client)
        query, _ = _start(app_client, handoff=True)
        safari = _new_client(api_app)
        page = _callback(safari, query["state"][0])
        safari.post(
            "/api/auth/oidc/confirm",
            data={"state": query["state"][0], "token": _confirm_token(page)},
        )
        r = app_client.post("/api/auth/oidc/poll")
        assert r.status_code == 403
        assert r.json()["detail"] == "not_linked"

    def test_the_app_cannot_confirm_by_itself(self, auth_client, api_app, oidc):
        """Whoever started the flow knows its state, not the token the
        provider window got: sending someone the link is not enough."""
        _link_admin(auth_client)
        app_client = _signed_out(auth_client)
        query, _ = _start(app_client, handoff=True)
        state = query["state"][0]
        _callback(_new_client(api_app), state)
        for data in ({"state": state}, {"state": state, "token": "guess"}):
            assert app_client.post("/api/auth/oidc/confirm", data=data).status_code == 400
        assert app_client.post("/api/auth/oidc/poll").status_code == 202

    def test_a_flow_ends_when_the_feature_is_turned_off(self, auth_client, api_app, oidc):
        _link_admin(auth_client)
        app_client = _signed_out(auth_client)
        query, _ = _start(app_client, handoff=True)
        oidc.settings.DEMO_MODE = True
        assert _callback(_new_client(api_app), query["state"][0]).status_code == 400
        assert app_client.post("/api/auth/oidc/poll").status_code == 404

    def test_a_flow_from_a_former_provider_is_dropped(self, auth_client, api_app, oidc):
        _link_admin(auth_client)
        app_client = _signed_out(auth_client)
        query, _ = _start(app_client, handoff=True)
        oidc.settings.OIDC_ISSUER = "https://other.example.com"
        assert _callback(_new_client(api_app), query["state"][0]).status_code == 400
        assert app_client.post("/api/auth/oidc/poll").status_code == 410

    def test_confirm_of_an_unknown_flow(self, client, oidc):
        client.post("/api/auth/setup", json={"username": "admin", "password": "password123"})
        r = client.post("/api/auth/oidc/confirm", data={"state": "nope"})
        assert r.status_code == 400

    def test_poll_without_a_flow(self, client, oidc):
        client.post("/api/auth/setup", json={"username": "admin", "password": "password123"})
        assert client.post("/api/auth/oidc/poll").status_code == 410


class TestUnlink:
    def test_unlink(self, auth_client, oidc):
        _link_admin(auth_client)
        assert auth_client.post("/api/auth/oidc/unlink").json() == {"ok": True}
        assert auth_client.get("/api/auth/me").json()["oidc_linked"] is False

    def test_needs_a_session(self, client, oidc):
        client.post("/api/auth/setup", json={"username": "admin", "password": "password123"})
        client.cookies.clear()
        assert client.post("/api/auth/oidc/unlink").status_code == 401
