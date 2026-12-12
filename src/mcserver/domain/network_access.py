"""What kind of internet address a router reports (public access)."""

from __future__ import annotations

import ipaddress
from enum import Enum

_SHARED_ADDRESS_SPACE = ipaddress.ip_network("100.64.0.0/10")
"""RFC 6598: addresses providers use for carrier-grade NAT (one public address shared by many customers)."""


class WanAddressKind(Enum):
    """How the router's own internet-side address can be reached."""

    PUBLIC = "public"
    """A public address: a port opened on the router is reachable from the internet."""
    SHARED = "shared"
    """Carrier-grade NAT: the provider shares one public address, so no port can be opened from home."""
    PRIVATE = "private"
    """A private address: this router sits behind another router (double NAT)."""
    UNKNOWN = "unknown"
    """The router did not say, or said something that is not an IPv4 address."""


def classify_wan_address(address: str | None) -> WanAddressKind:
    """Return what ``address`` (the router's internet-side IPv4 address) means for opening ports."""
    if not address:
        return WanAddressKind.UNKNOWN
    try:
        parsed = ipaddress.ip_address(address.strip())
    except ValueError:
        return WanAddressKind.UNKNOWN
    if parsed.version != 4 or parsed.is_unspecified:
        return WanAddressKind.UNKNOWN
    if parsed in _SHARED_ADDRESS_SPACE:
        return WanAddressKind.SHARED
    if parsed.is_private or parsed.is_loopback or parsed.is_link_local:
        return WanAddressKind.PRIVATE
    return WanAddressKind.PUBLIC


def is_lan_address(address: str | None) -> bool:
    """Return whether ``address`` is a private IPv4 address a router can forward a port to."""
    if not address:
        return False
    try:
        parsed = ipaddress.ip_address(address.strip())
    except ValueError:
        return False
    return parsed.version == 4 and parsed.is_private and not (parsed.is_loopback or parsed.is_unspecified)


def is_global_ipv6(address: str | None) -> bool:
    """Return whether ``address`` is a public IPv6 address others on the internet can connect to.

    Link-local, unique-local, documentation, Teredo and 6to4 addresses do not count.
    """
    if not address:
        return False
    try:
        parsed = ipaddress.ip_address(address.strip().split("%", 1)[0])
    except ValueError:
        return False
    if not isinstance(parsed, ipaddress.IPv6Address):
        return False
    # Checked by hand: Python's own list of special addresses differs between patch releases.
    tunnelled = parsed.sixtofour is not None or parsed.teredo is not None or parsed.ipv4_mapped is not None
    return parsed.is_global and not tunnelled


__all__ = ["WanAddressKind", "classify_wan_address", "is_global_ipv6", "is_lan_address"]
