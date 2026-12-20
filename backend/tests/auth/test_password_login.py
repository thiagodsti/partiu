"""Tests for PASSWORD_LOGIN: username-and-password sign-in only where allowed."""

from types import SimpleNamespace

import pytest


@pytest.fixture
def oidc(monkeypatch, test_db):
    """OpenID Connect configured (the policy only applies then), not a demo."""
    import backend.config as cfg

    s = cfg.settings
    monkeypatch.setattr(s, "OIDC_ISSUER", "https://id.example.com")
    monkeypatch.setattr(s, "OIDC_CLIENT_ID", "partiu")
    monkeypatch.setattr(s, "OIDC_CLIENT_SECRET", "s3cret")
    monkeypatch.setattr(s, "DEMO_MODE", False)
    monkeypatch.setattr(s, "PASSWORD_LOGIN", "enabled")
    return SimpleNamespace(settings=s)


@pytest.fixture
def mode(monkeypatch):
    import backend.config as cfg

    def set_mode(value: str, networks: str | None = None):
        monkeypatch.setattr(cfg.settings, "PASSWORD_LOGIN", value)
        if networks is not None:
            monkeypatch.setattr(cfg.settings, "PASSWORD_LOGIN_NETWORKS", networks)

    return set_mode


class TestPasswordLoginAllowed:
    def test_enabled_by_default(self, oidc):
        from backend.auth.password_login import password_login_allowed

        assert password_login_allowed("203.0.113.7") is True

    def test_disabled_refuses_everyone(self, oidc, mode):
        from backend.auth.password_login import password_login_allowed

        mode("disabled")
        assert password_login_allowed("192.168.1.10") is False
        assert password_login_allowed("203.0.113.7") is False

    def test_trusted_networks(self, oidc, mode):
        from backend.auth.password_login import password_login_allowed

        mode("trusted-networks")
        assert password_login_allowed("192.168.1.10") is True
        assert password_login_allowed("100.101.102.103") is True  # Tailscale
        assert password_login_allowed("::ffff:10.0.0.4") is True
        assert password_login_allowed("203.0.113.7") is False
        assert password_login_allowed("not-an-ip") is False
        assert password_login_allowed(None) is False

    def test_custom_networks(self, oidc, mode):
        from backend.auth.password_login import password_login_allowed

        mode("trusted-networks", "198.51.100.0/24, bogus")
        assert password_login_allowed("198.51.100.20") is True
        assert password_login_allowed("192.168.1.10") is False

    def test_unknown_mode_counts_as_disabled(self, oidc, mode):
        from backend.auth.password_login import password_login_allowed

        mode("off-please")
        assert password_login_allowed("192.168.1.10") is False

    def test_never_stricter_without_oidc(self, test_db, mode):
        from backend.auth.password_login import password_login_allowed

        mode("disabled")
        assert password_login_allowed("203.0.113.7") is True

    def test_never_stricter_on_a_demo(self, oidc, mode):
        from backend.auth.password_login import password_login_allowed

        mode("disabled")
        oidc.settings.DEMO_MODE = True
        assert password_login_allowed("203.0.113.7") is True


class TestRoutes:
    def _setup(self, client):
        client.post("/api/auth/setup", json={"username": "admin", "password": "password123"})
        client.cookies.clear()

    def test_login_refused_when_disabled(self, client, oidc, mode):
        self._setup(client)
        mode("disabled")
        r = client.post("/api/auth/login", json={"username": "admin", "password": "password123"})
        assert r.status_code == 403
        assert "session" not in client.cookies

    def test_two_factor_step_refused_too(self, client, oidc, mode):
        self._setup(client)
        mode("disabled")
        r = client.post("/api/auth/2fa/verify", json={"code": "123456"})
        assert r.status_code == 403

    def test_login_works_when_enabled(self, client, oidc):
        self._setup(client)
        r = client.post("/api/auth/login", json={"username": "admin", "password": "password123"})
        assert r.status_code == 200

    def test_public_config_tells_the_login_page(self, client, oidc, mode):
        self._setup(client)
        assert client.get("/api/auth/public-config").json()["password_login"] is True
        mode("disabled")
        assert client.get("/api/auth/public-config").json()["password_login"] is False
