"""Which router addresses allow opening a port (public access)."""

from __future__ import annotations

import pytest

from mcserver.domain.network_access import WanAddressKind, classify_wan_address, is_global_ipv6, is_lan_address


@pytest.mark.parametrize(
    ("address", "kind"),
    [
        ("93.184.216.34", WanAddressKind.PUBLIC),
        (" 8.8.8.8 ", WanAddressKind.PUBLIC),
        ("100.64.0.1", WanAddressKind.SHARED),
        ("100.127.255.254", WanAddressKind.SHARED),
        ("10.0.0.2", WanAddressKind.PRIVATE),
        ("172.16.5.4", WanAddressKind.PRIVATE),
        ("192.168.0.1", WanAddressKind.PRIVATE),
        ("169.254.1.1", WanAddressKind.PRIVATE),
        ("0.0.0.0", WanAddressKind.UNKNOWN),
        ("", WanAddressKind.UNKNOWN),
        (None, WanAddressKind.UNKNOWN),
        ("router", WanAddressKind.UNKNOWN),
        ("2001:db8::1", WanAddressKind.UNKNOWN),
    ],
)
def test_router_addresses_are_classified(address: str | None, kind: WanAddressKind) -> None:
    assert classify_wan_address(address) is kind


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("192.168.1.20", True),
        ("10.1.2.3", True),
        ("127.0.0.1", False),
        ("0.0.0.0", False),
        ("8.8.8.8", False),
        ("100.64.0.1", False),
        ("", False),
        (None, False),
        ("my-pc", False),
    ],
)
def test_only_private_ipv4_addresses_can_be_forwarded_to(address: str | None, expected: bool) -> None:
    assert is_lan_address(address) is expected


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("2a02:2378:1000::5", True),
        ("2a02:2378:1000::5%12", True),
        ("fd00::5", False),  # unique local
        ("fe80::1", False),  # link-local
        ("2001:db8::1", False),  # documentation
        ("2001:0:4136::1", False),  # Teredo
        ("2002:c000:204::1", False),  # 6to4
        ("::1", False),
        ("93.184.216.34", False),
        ("nonsense", False),
        (None, False),
    ],
)
def test_global_ipv6(address: str | None, expected: bool) -> None:
    assert is_global_ipv6(address) is expected
