"""Open-on-start in ``.mcserver/network.json`` and picking this PC's public IPv6 address (no network use)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mcserver.infrastructure import network
from mcserver.infrastructure.network_settings import FileNetworkSettings
from mcserver.infrastructure.server_data import ServerFolders


class Repository:
    def get(self, _server_id: str) -> Any:
        return type("Configuration", (), {"directory": "survival"})()


def test_open_on_start_round_trip_and_damage(tmp_path: Path) -> None:
    (tmp_path / "survival").mkdir()
    store = FileNetworkSettings(ServerFolders(tmp_path, Repository()))  # type: ignore[arg-type]
    assert store.load_open_on_start("survival") is False
    store.save_open_on_start("survival", True)
    assert store.load_open_on_start("survival") is True
    path = tmp_path / "survival" / ".mcserver" / "network.json"
    assert json.loads(path.read_text(encoding="utf-8"))["open_port_on_start"] is True
    path.write_text('{"open_port_on_start": "yes"}', encoding="utf-8")
    assert store.load_open_on_start("survival") is False
    path.write_text("{broken", encoding="utf-8")
    assert store.load_open_on_start("survival") is False


TEMPORARY = "2a02:2378:1000:5:a1b2:c3d4:e5f6:1"
STEADY = "2a02:2378:1000:5::abcd"


@pytest.mark.parametrize(
    ("outgoing", "host_addresses", "expected"),
    [
        (TEMPORARY, [TEMPORARY, STEADY, "fd00::1"], STEADY),  # the steadier address in the same /64
        (TEMPORARY, [TEMPORARY], TEMPORARY),
        (None, ["fe80::1", STEADY], STEADY),  # no outgoing route, but the PC has one
        ("fd00::1", ["fd00::1"], None),  # unique-local only
        (None, [], None),
    ],
)
def test_global_ipv6_address_prefers_a_steady_one(
    monkeypatch: pytest.MonkeyPatch, outgoing: str | None, host_addresses: list[str], expected: str | None
) -> None:
    monkeypatch.setattr(network, "_outgoing_ipv6", lambda: outgoing)
    entries = [(0, 0, 0, "", (address, 0, 0, 0)) for address in host_addresses]
    monkeypatch.setattr(network.socket, "getaddrinfo", lambda *_args: entries)
    assert network.global_ipv6_address() == expected
