"""OidcProvider against a fake provider: discovery, the token exchange, userinfo."""

import base64
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from backend.auth.oidc import OidcError, OidcProvider

ISSUER = "https://id.example.com"
DISCOVERY = {
    "authorization_endpoint": f"{ISSUER}/authorize",
    "token_endpoint": f"{ISSUER}/token",
    "userinfo_endpoint": f"{ISSUER}/userinfo",
}


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "error",
                request=httpx.Request("GET", ISSUER),
                response=None,  # type: ignore[arg-type]
            )


@pytest.fixture
def provider(monkeypatch):
    import backend.config as cfg

    monkeypatch.setattr(cfg.settings, "OIDC_ISSUER", ISSUER)
    monkeypatch.setattr(cfg.settings, "OIDC_CLIENT_ID", "partiu")
    monkeypatch.setattr(cfg.settings, "OIDC_CLIENT_SECRET", "s3cret")
    return OidcProvider()


class TestDiscovery:
    def test_reads_and_caches(self, provider, monkeypatch):
        calls = []

        def get(url, timeout):
            calls.append(url)
            return FakeResponse(DISCOVERY)

        monkeypatch.setattr(httpx, "get", get)
        assert provider.discovery() == DISCOVERY
        provider.discovery()
        assert calls == [f"{ISSUER}/.well-known/openid-configuration"]

    def test_unreachable_provider(self, provider, monkeypatch):
        def get(url, timeout):
            raise httpx.ConnectError("down")

        monkeypatch.setattr(httpx, "get", get)
        with pytest.raises(OidcError) as e:
            provider.discovery()
        assert e.value.code == "provider_unavailable"

    def test_incomplete_document(self, provider, monkeypatch):
        monkeypatch.setattr(httpx, "get", lambda url, timeout: FakeResponse({"issuer": ISSUER}))
        with pytest.raises(OidcError):
            provider.discovery()

    def test_authorization_url(self, provider, monkeypatch):
        monkeypatch.setattr(httpx, "get", lambda url, timeout: FakeResponse(DISCOVERY))
        url = provider.authorization_url("st", "ch", "https://app/cb")
        assert url.startswith(f"{ISSUER}/authorize?")
        assert "state=st" in url and "code_challenge=ch" in url


class TestFetchIdentity:
    def _wire(self, monkeypatch, token_payload, userinfo_payload, userinfo_status=200):
        sent = {}

        def get(url, timeout=None, headers=None):
            if url.endswith("openid-configuration"):
                return FakeResponse(DISCOVERY)
            sent["userinfo_headers"] = headers
            return FakeResponse(userinfo_payload, userinfo_status)

        def post(url, data, headers, timeout):
            sent.update(token_url=url, data=data, headers=headers)
            return FakeResponse(token_payload)

        monkeypatch.setattr(httpx, "get", get)
        monkeypatch.setattr(httpx, "post", post)
        return sent

    def test_exchanges_code_and_reads_userinfo(self, provider, monkeypatch):
        sent = self._wire(
            monkeypatch, {"access_token": "at"}, {"sub": "u1", "preferred_username": "thiago"}
        )
        claims = provider.fetch_identity("code", "verifier", "https://app/cb")
        assert claims["sub"] == "u1"
        assert sent["data"]["code_verifier"] == "verifier"
        assert sent["data"]["redirect_uri"] == "https://app/cb"
        assert sent["headers"] == {
            "Authorization": "Basic " + base64.b64encode(b"partiu:s3cret").decode()
        }
        assert sent["userinfo_headers"] == {"Authorization": "Bearer at"}

    def test_no_access_token(self, provider, monkeypatch):
        self._wire(monkeypatch, {"error": "invalid_grant"}, {})
        with pytest.raises(OidcError):
            provider.fetch_identity("code", "verifier", "https://app/cb")

    def test_userinfo_without_subject(self, provider, monkeypatch):
        self._wire(monkeypatch, {"access_token": "at"}, {"name": "x"})
        with pytest.raises(OidcError):
            provider.fetch_identity("code", "verifier", "https://app/cb")

    def test_userinfo_error(self, provider, monkeypatch):
        self._wire(monkeypatch, {"access_token": "at"}, {}, userinfo_status=401)
        with pytest.raises(OidcError):
            provider.fetch_identity("code", "verifier", "https://app/cb")


class TestRequests:
    def test_authorization_endpoint_keeps_its_query(self, provider, monkeypatch):
        document = {
            **DISCOVERY,
            "authorization_endpoint": "https://id.example/authorize?tenant=work",
        }
        monkeypatch.setattr(
            httpx, "get", lambda url, timeout=None, headers=None: FakeResponse(document)
        )
        url = urlsplit(provider.authorization_url("st", "ch", "https://app/cb"))
        query = parse_qs(url.query)
        assert url.path == "/authorize"
        assert query["tenant"] == ["work"]
        assert query["response_type"] == ["code"]
        assert query["state"] == ["st"]

    def test_client_credentials_are_form_encoded(self):
        from backend.auth.oidc import _basic_auth

        header = _basic_auth("my client", "a+b/c%d:e")
        decoded = base64.b64decode(header.removeprefix("Basic ")).decode()
        assert decoded == "my+client:a%2Bb%2Fc%25d%3Ae"
