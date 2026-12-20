"""Tests for backend.validation (shared SSRF-prevention validators)."""

import pytest


class TestValidateExternalHost:
    def test_rejects_empty(self):
        from backend.validation import validate_external_host

        with pytest.raises(ValueError, match="cannot be empty"):
            validate_external_host("", "IMAP host")

    def test_rejects_localhost(self):
        from backend.validation import validate_external_host

        with pytest.raises(ValueError, match="local address"):
            validate_external_host("localhost", "IMAP host")

    def test_rejects_loopback_ip(self):
        from backend.validation import validate_external_host

        with pytest.raises(ValueError, match="private or local address"):
            validate_external_host("127.0.0.1", "IMAP host")

    def test_rejects_private_ip(self):
        from backend.validation import validate_external_host

        with pytest.raises(ValueError, match="private or local address"):
            validate_external_host("192.168.1.1", "IMAP host")

    def test_allows_public_host(self):
        from backend.validation import validate_external_host

        validate_external_host("imap.gmail.com", "IMAP host")  # should not raise

    def test_message_uses_field_name(self):
        from backend.validation import validate_external_host

        with pytest.raises(ValueError, match="^Custom field cannot be empty$"):
            validate_external_host("", "Custom field")


class TestValidateExternalUrl:
    def test_empty_returns_empty(self):
        from backend.validation import validate_external_url

        assert validate_external_url("", "Immich URL") == ""

    def test_rejects_non_http_scheme(self):
        from backend.validation import validate_external_url

        with pytest.raises(ValueError, match="must use http or https"):
            validate_external_url("ftp://example.com", "Immich URL")

    def test_rejects_missing_hostname(self):
        from backend.validation import validate_external_url

        with pytest.raises(ValueError, match="missing a hostname"):
            validate_external_url("http://", "Immich URL")

    def test_rejects_localhost(self):
        from backend.validation import validate_external_url

        with pytest.raises(ValueError, match="local address"):
            validate_external_url("http://localhost:2283", "Immich URL")

    def test_rejects_private_ip(self):
        from backend.validation import validate_external_url

        with pytest.raises(ValueError, match="private or local address"):
            validate_external_url("http://10.0.0.5:2283", "Immich URL")

    def test_allows_public_url(self):
        from backend.validation import validate_external_url

        assert validate_external_url("https://immich.example.com", "Immich URL") == (
            "https://immich.example.com"
        )


class TestNonPublicTargets:
    """Everything that is not the public internet is refused, not just RFC 1918."""

    @pytest.mark.parametrize(
        "host",
        ["100.120.84.111", "100.100.100.100", "169.254.169.254", "0.0.0.0", "::1", "fd7a:115c::53"],
    )
    def test_rejects(self, host):
        from backend.validation import validate_external_host

        with pytest.raises(ValueError, match="private or local address"):
            validate_external_host(host, "IMAP host")

    def test_rejects_tailscale_url(self):
        from backend.validation import validate_external_url

        with pytest.raises(ValueError, match="private or local address"):
            validate_external_url("https://100.120.84.111", "Immich URL")


class TestUrlShape:
    @pytest.mark.parametrize(
        "url",
        [
            "https://photos.example.com/?x=",
            "https://photos.example.com/#x",
            "https://user:pw@photos.example.com",
            "https://photos.example.com/router/admin?",
        ],
    )
    def test_rejects_query_fragment_credentials(self, url):
        from backend.validation import validate_external_url

        with pytest.raises(ValueError, match="credentials, a query or a fragment"):
            validate_external_url(url, "Immich URL")

    def test_allows_a_path(self):
        from backend.validation import validate_external_url

        assert validate_external_url("https://8.8.8.8/immich", "Immich URL")


class TestStrict:
    def test_unresolvable_allowed_when_saving(self, monkeypatch):
        import socket

        from backend.validation import validate_external_url

        def fail(*a, **k):
            raise socket.gaierror("no such name")

        monkeypatch.setattr(socket, "getaddrinfo", fail)
        assert validate_external_url("https://later.example.com", "Immich URL")

    def test_unresolvable_refused_before_connecting(self, monkeypatch):
        import socket

        from backend.validation import validate_external_host, validate_external_url

        def fail(*a, **k):
            raise socket.gaierror("no such name")

        monkeypatch.setattr(socket, "getaddrinfo", fail)
        with pytest.raises(ValueError, match="could not be resolved"):
            validate_external_url("https://later.example.com", "Immich URL", strict=True)
        with pytest.raises(ValueError, match="could not be resolved"):
            validate_external_host("imap.later.example.com", "IMAP host", strict=True)

    def test_empty_url_refused_before_connecting(self):
        from backend.validation import validate_external_url

        with pytest.raises(ValueError, match="not configured"):
            validate_external_url("", "Immich URL", strict=True)

    def test_name_that_moved_to_the_lan_is_refused(self, monkeypatch):
        import socket

        from backend.validation import validate_external_url

        monkeypatch.setattr(
            socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("192.168.1.188", 0))]
        )
        with pytest.raises(ValueError, match="private or local address"):
            validate_external_url("https://photos.example.com", "Immich URL", strict=True)


class TestAllowedHosts:
    def test_listed_host_may_be_private(self, monkeypatch):
        import socket

        import backend.config as cfg
        from backend.validation import validate_external_url

        monkeypatch.setattr(cfg.settings, "SSRF_ALLOWED_HOSTS", "immich.home.lan, other.lan")
        monkeypatch.setattr(
            socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("100.120.84.111", 0))]
        )
        assert validate_external_url("https://Immich.Home.Lan", "Immich URL", strict=True)
        with pytest.raises(ValueError, match="private or local address"):
            validate_external_url("https://unlisted.lan", "Immich URL", strict=True)

    def test_localhost_never_allowed(self, monkeypatch):
        import backend.config as cfg
        from backend.validation import validate_external_url

        monkeypatch.setattr(cfg.settings, "SSRF_ALLOWED_HOSTS", "localhost")
        with pytest.raises(ValueError, match="local address"):
            validate_external_url("http://localhost:2283", "Immich URL")


class TestTrailingDot:
    def test_allowlist_entry_with_a_dot_matches(self, monkeypatch):
        import socket

        import backend.config as cfg
        from backend.validation import validate_external_url

        monkeypatch.setattr(cfg.settings, "SSRF_ALLOWED_HOSTS", "immich.home.lan.")
        monkeypatch.setattr(
            socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("192.168.1.188", 0))]
        )
        assert validate_external_url("https://immich.home.lan", "Immich URL", strict=True)
        assert validate_external_url("https://immich.home.lan.", "Immich URL", strict=True)

    def test_lookup_keeps_the_absolute_name(self, monkeypatch):
        import socket

        from backend.validation import validate_external_host

        seen = []

        def lookup(host, *a, **k):
            seen.append(host)
            return [(2, 1, 6, "", ("8.8.8.8", 0))]

        monkeypatch.setattr(socket, "getaddrinfo", lookup)
        validate_external_host("imap.example.com.", "IMAP host", strict=True)
        assert seen == ["imap.example.com."]

    def test_localhost_with_a_dot_refused(self):
        from backend.validation import validate_external_host

        with pytest.raises(ValueError, match="local address"):
            validate_external_host("localhost.", "IMAP host")
