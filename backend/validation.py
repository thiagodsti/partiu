"""Shared SSRF-prevention validators for user-supplied network targets (IMAP
host, Immich URL, ...). Raises plain ValueError — callers translate that into
their own feature-specific error type.

Any user can set these targets, and the server then connects to them, so a
target must be a public internet address: anything else (the LAN, loopback,
link-local, the 100.64.0.0/10 range Tailscale and carrier NAT use, reserved
ranges) could be used to reach machines next to the server. The one exception is
a hostname the operator lists in SSRF_ALLOWED_HOSTS, such as a self-hosted
Immich on the LAN.

Two moments are checked: when the target is saved (lenient about a name that
does not resolve yet, so a typo is not a crash) and right before every
connection (strict: a name that does not resolve, or resolves somewhere it must
not, is refused). The second check is what stops a name that was public when it
was saved and points at the LAN later.
"""

import ipaddress
import socket
from urllib.parse import urlparse

_LOCAL_NAMES = ("localhost", "localhost.localdomain")


def _allowed_hosts() -> set[str]:
    from .config import settings

    return {
        h.strip().lower().rstrip(".")
        for h in settings.SSRF_ALLOWED_HOSTS.split(",")
        if h.strip().rstrip(".")
    }


def _is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True for an address on the public internet. `is_global` is False for the
    private, loopback, link-local, shared (100.64.0.0/10) and reserved ranges;
    `is_private` alone misses 100.64.0.0/10, which is where Tailscale lives."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _check_host(host: str, field_name: str, strict: bool, local_msg: str, private_msg: str) -> None:
    # The lookup uses the name exactly as the connection will (a trailing dot
    # makes it absolute: no resolver search list); comparisons ignore the dot.
    host = host.strip().lower()
    name = host.rstrip(".")
    if name in _LOCAL_NAMES:
        raise ValueError(f"{field_name} {local_msg}")
    if name in _allowed_hosts():
        return
    try:
        infos = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError) as e:
        if strict:
            raise ValueError(f"{field_name} could not be resolved") from e
        return  # Not resolvable yet: checked again before every connection.
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
        if not _is_public(ip):
            raise ValueError(
                f"{field_name} {private_msg} (an admin can allow this host with SSRF_ALLOWED_HOSTS)"
            )


def validate_external_host(host: str, field_name: str = "Host", *, strict: bool = False) -> None:
    """Reject empty, localhost, or non-public hosts. `strict` (right before
    connecting) also rejects a host that does not resolve."""
    if not host or not host.strip():
        raise ValueError(f"{field_name} cannot be empty")
    _check_host(
        host,
        field_name,
        strict,
        "cannot be a local address",
        "cannot be a private or local address",
    )


def validate_external_url(url: str, field_name: str = "URL", *, strict: bool = False) -> str:
    """Validate a user-supplied HTTP/HTTPS base URL and reject non-public
    targets. A base URL has no credentials, query or fragment: requests append a
    path to it, and a "?" would turn that path into a query string, letting the
    URL reach any path on the target. `strict` as in validate_external_host."""
    url = url.strip()
    if not url:
        if strict:
            raise ValueError(f"{field_name} is not configured")
        return url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"{field_name} must use http or https")
    hostname = parsed.hostname
    if not hostname:
        raise ValueError(f"{field_name} is missing a hostname")
    if parsed.username or parsed.password or "?" in url or "#" in url:
        raise ValueError(f"{field_name} must not contain credentials, a query or a fragment")
    _check_host(
        hostname,
        field_name,
        strict,
        "cannot point to a local address",
        "cannot point to a private or local address",
    )
    return url
