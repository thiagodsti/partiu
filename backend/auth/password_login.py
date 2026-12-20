"""Whether a sign-in with username and password is allowed for a request.

PASSWORD_LOGIN in the environment:
  enabled           (default) anyone may sign in with a password;
  trusted-networks  only from PASSWORD_LOGIN_NETWORKS (by default the private
                    ranges and Tailscale's 100.64.0.0/10): from anywhere else the
                    OpenID Connect provider is the only way in, so a public
                    install offers no password form to guess at, while the
                    owner keeps a way in at home when the provider is down;
  disabled          never: the provider is the only way in.

Never stricter than "enabled" while OpenID Connect is off (that would lock
everyone out) or on a demo (its password is the point). An unknown value counts
as "disabled", the safe reading of a typo, since the provider still works. The
client address is the one uvicorn reports: behind a reverse proxy, set
FORWARDED_ALLOW_IPS to the proxy so X-Forwarded-For is believed, or every
request would seem to come from the proxy.
"""

import ipaddress
import logging
from functools import lru_cache

logger = logging.getLogger(__name__)

_MODES = ("enabled", "trusted-networks", "disabled")


@lru_cache(maxsize=4)
def _networks(spec: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    nets = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            logger.warning("PASSWORD_LOGIN_NETWORKS: ignoring %r, not a network", part)
    return tuple(nets)


def _mode() -> str:
    from ..config import settings

    mode = settings.PASSWORD_LOGIN.strip().lower()
    if mode not in _MODES:
        logger.warning("PASSWORD_LOGIN=%r is not one of %s: treated as disabled", mode, _MODES)
        return "disabled"
    return mode


def password_login_allowed(client_ip: str | None) -> bool:
    from ..config import settings

    if settings.DEMO_MODE or not settings.oidc_enabled:
        return True
    mode = _mode()
    if mode == "enabled":
        return True
    if mode == "disabled" or not client_ip:
        return False
    try:
        ip = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in net for net in _networks(settings.PASSWORD_LOGIN_NETWORKS))
