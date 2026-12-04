"""This computer's addresses: on the local network (M3-GUI-05) and its public IPv6 address (2.1)."""

from __future__ import annotations

import ipaddress
import socket

from mcserver.domain.network_access import is_global_ipv6

# A documentation address (RFC 5737): connecting a UDP socket only picks the outgoing interface; nothing is sent.
_PROBE_TARGET = ("192.0.2.1", 9)
_PROBE_TARGET_V6 = ("2001:db8::1", 9)


def _usable(address: str) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return parsed.version == 4 and not (parsed.is_loopback or parsed.is_link_local or parsed.is_unspecified)


def lan_ipv4_address() -> str | None:
    """Return the IPv4 address other computers on the LAN can reach, or ``None`` when there is none."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(_PROBE_TARGET)
            address = str(probe.getsockname()[0])
        if _usable(address):
            return address
    except OSError:
        pass
    try:
        candidates = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return None
    return next((address for address in candidates if _usable(address)), None)


def _outgoing_ipv6() -> str | None:
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as probe:
            probe.connect(_PROBE_TARGET_V6)
            return str(probe.getsockname()[0]).split("%", 1)[0]
    except OSError:
        return None


def _host_ipv6_addresses() -> list[str]:
    try:
        entries = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET6)
    except OSError:
        return []
    found: list[str] = []
    for entry in entries:
        address = str(entry[4][0]).split("%", 1)[0]
        if is_global_ipv6(address) and address not in found:
            found.append(address)
    return found


def global_ipv6_address() -> str | None:
    """Return a public IPv6 address of this PC, or ``None`` when it has none.

    Windows sends from a temporary address that changes daily; when the PC has another address in
    the same network (/64), that steadier one is returned instead.
    """
    outgoing = _outgoing_ipv6()
    candidates = _host_ipv6_addresses()
    if is_global_ipv6(outgoing) and outgoing is not None:
        network = ipaddress.ip_network(f"{outgoing}/64", strict=False)
        steadier = [a for a in candidates if a != outgoing and ipaddress.ip_address(a) in network]
        return steadier[0] if steadier else outgoing
    return candidates[0] if candidates else None
