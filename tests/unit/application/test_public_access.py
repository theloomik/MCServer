"""Opening the server port on the router, remembering it, closing it and checking it from outside."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from mcserver.application.public_access import (
    AccessVerdict,
    InternetCheckUnavailable,
    PortMappingError,
    PublicAccess,
    Router,
)
from mcserver.application.server_address import ServerAddress

LAN = "192.168.1.20"


class Addresses:
    def __init__(self, ports: dict[str, int] | None = None, host: str | None = LAN) -> None:
        self.ports = ports or {"survival": 25599}
        self.host = host

    def address(self, server_id: str) -> ServerAddress | None:
        if self.host is None:
            return None
        return ServerAddress(self.host, self.ports.get(server_id, 25565))


@dataclass
class FakeMapper:
    router: Router | None = field(default_factory=lambda: Router("Home router", "handle"))
    external: str | None = "93.184.216.34"
    refuse: PortMappingError | None = None
    existing: dict[int, str] = field(default_factory=dict)
    added: list[tuple[int, str, str]] = field(default_factory=list)
    removed: list[int] = field(default_factory=list)
    searched_from: list[str] = field(default_factory=list)
    fail_remove: bool = False

    def find_router(self, lan_host: str) -> Router | None:
        self.searched_from.append(lan_host)
        return self.router

    def external_address(self, router: Router) -> str | None:
        if self.external == "error":
            raise PortMappingError("no answer")
        return self.external

    def add_mapping(self, router: Router, port: int, lan_host: str, description: str) -> None:
        if port in self.existing and self.existing[port] != lan_host:
            raise PortMappingError("ConflictInMappingEntry", 718)
        if self.refuse is not None:
            raise self.refuse
        self.added.append((port, lan_host, description))
        self.existing[port] = lan_host

    def remove_mapping(self, router: Router, port: int) -> None:
        if self.fail_remove:
            raise PortMappingError("router gone")
        self.removed.append(port)
        self.existing.pop(port, None)

    def mapping_target(self, router: Router, port: int) -> str | None:
        return self.existing.get(port)


@dataclass
class FakeInternet:
    address: str = "93.184.216.34"
    reachable: bool = True
    asked: list[tuple[str, int]] = field(default_factory=list)

    def public_address(self) -> str:
        return self.address

    def is_reachable(self, host: str, port: int) -> bool:
        self.asked.append((host, port))
        return self.reachable


def access(
    mapper: FakeMapper | None = None, addresses: Addresses | None = None, internet: FakeInternet | None = None
) -> PublicAccess:
    return PublicAccess(addresses or Addresses(), lambda: LAN, mapper or FakeMapper(), internet)  # type: ignore[arg-type]


def test_opening_forwards_the_server_port_to_this_pc() -> None:
    mapper = FakeMapper()
    service = access(mapper)

    status = service.open_port("survival")

    assert status.verdict is AccessVerdict.OPEN and status.is_open
    assert mapper.searched_from == [LAN]
    assert mapper.added == [(25599, LAN, "MCServer 25599")]
    assert str(status.public_address) == "93.184.216.34:25599"
    assert status.router_name == "Home router"
    assert service.status("survival") == status


def test_no_router_shared_address_and_no_network_do_not_forward() -> None:
    assert access(FakeMapper(router=None)).open_port("survival").verdict is AccessVerdict.NO_ROUTER

    for address in ("100.64.3.4", "192.168.0.2"):
        mapper = FakeMapper(external=address)
        status = access(mapper).open_port("survival")
        assert status.verdict is AccessVerdict.SHARED_ADDRESS
        assert status.public_host == address and status.public_address is None
        assert mapper.added == []

    offline = PublicAccess(Addresses(host=None), lambda: None, FakeMapper())  # type: ignore[arg-type]
    status = offline.open_port("survival")
    assert status.verdict is AccessVerdict.NO_NETWORK and status.lan_host is None


def test_a_refusal_is_explained_and_an_unknown_public_address_still_opens() -> None:
    refused = access(FakeMapper(refuse=PortMappingError("NotAuthorized", 606))).open_port("survival")
    assert refused.verdict is AccessVerdict.REFUSED and refused.reason == "NotAuthorized"

    unknown = access(FakeMapper(external="error")).open_port("survival")
    assert unknown.verdict is AccessVerdict.OPEN and unknown.public_address is None


def test_a_port_already_forwarded_here_counts_as_open_but_not_one_forwarded_elsewhere() -> None:
    ours = access(FakeMapper(existing={25599: LAN}))
    ours_mapper = FakeMapper(existing={25599: LAN}, refuse=PortMappingError("ConflictInMappingEntry", 718))
    assert access(ours_mapper).open_port("survival").is_open
    assert ours.open_port("survival").is_open

    taken = access(FakeMapper(existing={25599: "192.168.1.99"})).open_port("survival")
    assert taken.verdict is AccessVerdict.REFUSED and "192.168.1.99" in (taken.reason or "")


def test_server_ip_on_the_lan_is_used_and_other_bindings_fall_back_to_this_pc() -> None:
    mapper = FakeMapper()
    bound = PublicAccess(Addresses(host="192.168.1.50"), lambda: LAN, mapper)  # type: ignore[arg-type]
    assert bound.local_target("survival") == ("192.168.1.50", 25599)

    anywhere = PublicAccess(Addresses(host="0.0.0.0"), lambda: LAN, mapper)  # type: ignore[arg-type]
    assert anywhere.local_target("survival") == (LAN, 25599)


def test_closing_removes_the_forward_only_when_no_other_server_uses_the_port() -> None:
    mapper = FakeMapper()
    service = access(mapper, Addresses({"survival": 25599, "creative": 25599}))
    service.open_port("survival")
    service.open_port("creative")

    service.close_port("survival")
    assert mapper.removed == [] and service.status("survival") is None
    service.close_port("creative")
    assert mapper.removed == [25599]
    service.close_port("creative")  # nothing open any more: nothing happens
    assert mapper.removed == [25599]


def test_a_failed_close_keeps_the_port_recorded_so_exit_can_try_again() -> None:
    mapper = FakeMapper(fail_remove=True)
    service = access(mapper)
    service.open_port("survival")

    with pytest.raises(PortMappingError):
        service.close_port("survival")
    status = service.status("survival")
    assert status is not None and status.is_open

    mapper.fail_remove = False
    service.close_all()
    assert mapper.removed == [25599] and service.status("survival") is None


def test_exit_closes_every_port_and_never_raises() -> None:
    mapper = FakeMapper(fail_remove=True)
    service = access(mapper, Addresses({"survival": 25599, "creative": 25600}))
    service.open_port("survival")
    service.open_port("creative")

    service.close_all()  # the router refuses: logged, not raised

    assert service.status("survival") is None and service.status("creative") is None


def test_check_from_the_internet_uses_the_router_address_or_asks_for_one() -> None:
    internet = FakeInternet(address="81.30.10.7", reachable=False)
    service = access(FakeMapper(), internet=internet)

    before = service.check_from_internet("survival")
    assert before.address == ServerAddress("81.30.10.7", 25599) and not before.reachable

    service.open_port("survival")
    internet.reachable = True
    after = service.check_from_internet("survival")
    assert after.reachable and internet.asked[-1] == ("93.184.216.34", 25599)


def test_check_needs_a_service_and_a_public_answer() -> None:
    assert not access().can_check_from_internet
    with pytest.raises(InternetCheckUnavailable):
        access().check_from_internet("survival")
    with pytest.raises(InternetCheckUnavailable):
        access(internet=FakeInternet(address="10.0.0.1")).check_from_internet("survival")


class Choices:
    def __init__(self, broken: bool = False) -> None:
        self.saved: dict[str, bool] = {}
        self.broken = broken

    def load_open_on_start(self, server_id: str) -> bool:
        if self.broken:
            raise OSError("disk gone")
        return self.saved.get(server_id, False)

    def save_open_on_start(self, server_id: str, enabled: bool) -> None:
        self.saved[server_id] = enabled


def test_open_on_start_is_remembered_per_server() -> None:
    assert not PublicAccess(Addresses(), lambda: LAN, FakeMapper()).can_open_on_start  # type: ignore[arg-type]
    choices = Choices()
    access = PublicAccess(Addresses(), lambda: LAN, FakeMapper(), settings=choices)  # type: ignore[arg-type]
    assert access.can_open_on_start and not access.opens_on_start("survival")
    access.set_open_on_start("survival", True)
    assert access.opens_on_start("survival") and not access.opens_on_start("creative")
    broken = PublicAccess(Addresses(), lambda: LAN, FakeMapper(), settings=Choices(broken=True))  # type: ignore[arg-type]
    assert not broken.opens_on_start("survival")


@pytest.mark.parametrize(
    ("ipv6", "bound", "expected"),
    [
        ("2a02:2378:1000::5", LAN, "[2a02:2378:1000::5]:25599"),
        (None, LAN, None),
        ("fd12::5", LAN, None),
        ("2a02:2378:1000::5", "10.0.0.7", None),  # server-ip bound to another IPv4 address
        ("2a02:2378:1000::5", "2a02:2378:1000::9", "[2a02:2378:1000::9]:25599"),  # bound to an IPv6 address
    ],
)
def test_ipv6_address(ipv6: str | None, bound: str, expected: str | None) -> None:
    access = PublicAccess(Addresses(host=bound), lambda: LAN, FakeMapper(), ipv6_host=lambda: ipv6)  # type: ignore[arg-type]
    address = access.ipv6_address("survival")
    assert (str(address) if address is not None else None) == expected
    assert PublicAccess(Addresses(), lambda: LAN, FakeMapper()).ipv6_address("survival") is None  # type: ignore[arg-type]


def test_ipv6_hosts_are_bracketed() -> None:
    assert str(ServerAddress("2a02:2378::5", 25565)) == "[2a02:2378::5]"
    assert str(ServerAddress("2a02:2378::5", 25599)) == "[2a02:2378::5]:25599"
    assert str(ServerAddress(LAN, 25599)) == f"{LAN}:25599"
