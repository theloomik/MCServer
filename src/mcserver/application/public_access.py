"""Let friends outside the home network join: open the server port on the router, check it, or explain why not.

MCServer asks the router to forward the server's TCP port (UPnP). This only helps when the router
itself has a public internet address; behind carrier-grade NAT or a second router no port can be
opened from this PC, and a tunnel (for example playit.gg) is the way out. Ports MCServer opened are
closed again when MCServer exits. Checking from the internet is a separate, explicit step because it
asks an outside service to connect to the user's public address.

A server can have its port opened by itself every time it starts (2.1, off by default, stored per
server). When this PC has a public IPv6 address, friends with IPv6 can connect to it directly,
without any port forwarding, as long as the router lets incoming IPv6 connections through.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from mcserver.application.server_address import DEFAULT_PORT, ServerAddress, ServerAddressLookup
from mcserver.domain.network_access import WanAddressKind, classify_wan_address, is_global_ipv6, is_lan_address

_logger = logging.getLogger(__name__)

MAPPING_DESCRIPTION = "MCServer"
"""How the forwarded port is labelled in the router's settings."""
CONFLICT_IN_MAPPING = 718
"""UPnP error: the external port is already forwarded to another device."""


class PortMappingError(RuntimeError):
    """The router refused or did not answer a port-forwarding request."""

    def __init__(self, reason: str, code: int | None = None) -> None:
        """Describe the failure; ``code`` is the UPnP error code, if the router sent one."""
        self.reason = reason
        self.code = code
        super().__init__(f"UPnP error {code}: {reason}" if code is not None else reason)


class InternetCheckUnavailable(RuntimeError):
    """The outside check service could not be reached or answered something unexpected."""

    def __init__(self, reason: str) -> None:
        """Describe why the check did not work."""
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class Router:
    """A router that accepts port-forwarding requests; ``handle`` belongs to the ``PortMapper``."""

    name: str
    handle: object


class PortMapper(Protocol):
    """Port forwarding on the local router."""

    def find_router(self, lan_host: str) -> Router | None:
        """Return the router reachable from ``lan_host`` that accepts requests, or ``None``."""

    def external_address(self, router: Router) -> str | None:
        """Return the router's internet-side address, or ``None`` when it does not say."""

    def add_mapping(self, router: Router, port: int, lan_host: str, description: str) -> None:
        """Forward TCP ``port`` to ``lan_host``; raise ``PortMappingError``."""

    def remove_mapping(self, router: Router, port: int) -> None:
        """Stop forwarding TCP ``port``; a port that is not forwarded is fine. Raise ``PortMappingError``."""

    def mapping_target(self, router: Router, port: int) -> str | None:
        """Return the device TCP ``port`` is forwarded to, or ``None``. Raise ``PortMappingError``."""


class NetworkSettingsStore(Protocol):
    """Each server's network choices."""

    def load_open_on_start(self, server_id: str) -> bool:
        """Return whether the port is opened when the server starts (``False`` when unknown)."""

    def save_open_on_start(self, server_id: str, enabled: bool) -> None:
        """Store the choice atomically."""


class InternetCheck(Protocol):
    """An outside service that looks at this network from the internet."""

    def public_address(self) -> str:
        """Return this network's public IPv4 address; raise ``InternetCheckUnavailable``."""

    def is_reachable(self, host: str, port: int) -> bool:
        """Return whether a Minecraft server answers at ``host:port``; raise ``InternetCheckUnavailable``."""


class AccessVerdict(Enum):
    """The outcome of trying to open the port."""

    OPEN = "open"
    """The router forwards the port."""
    NO_ROUTER = "no_router"
    """No router answered (UPnP is off or not supported)."""
    SHARED_ADDRESS = "shared_address"
    """The router has no public address of its own (carrier-grade NAT or a second router)."""
    REFUSED = "refused"
    """The router answered but did not forward the port."""
    NO_NETWORK = "no_network"
    """This PC has no local network address."""


@dataclass(frozen=True, slots=True)
class PublicAccessStatus:
    """What is known about reaching one server from the internet."""

    server_id: str
    port: int
    lan_host: str | None
    verdict: AccessVerdict
    public_host: str | None = None
    """The router's public address (``OPEN``) or the private one it reported (``SHARED_ADDRESS``)."""
    router_name: str | None = None
    reason: str | None = None
    """Why the router refused (``REFUSED``)."""

    @property
    def is_open(self) -> bool:
        """Return whether MCServer forwards the port now."""
        return self.verdict is AccessVerdict.OPEN

    @property
    def public_address(self) -> ServerAddress | None:
        """Return the address friends type, when the port is open and the public address is known."""
        if self.verdict is AccessVerdict.OPEN and self.public_host:
            return ServerAddress(self.public_host, self.port)
        return None


@dataclass(frozen=True, slots=True)
class ReachabilityResult:
    """The answer of a check from the internet."""

    server_id: str
    address: ServerAddress
    reachable: bool


@dataclass(slots=True)
class _Mapping:
    router: Router
    port: int
    server_ids: set[str]


class PublicAccess:
    """Open and close the server port on the router, remember what is open, and check it from outside.

    Calls block on the network (a few seconds at most): run them off the GUI thread.
    """

    def __init__(
        self,
        addresses: ServerAddressLookup,
        lan_host: Callable[[], str | None],
        mapper: PortMapper,
        internet: InternetCheck | None = None,
        settings: NetworkSettingsStore | None = None,
        ipv6_host: Callable[[], str | None] | None = None,
    ) -> None:
        """Read ports through ``addresses``; ``lan_host`` returns this PC's LAN address.

        ``settings`` keeps "open the port on start"; ``ipv6_host`` returns this PC's public IPv6 address.
        """
        self._addresses = addresses
        self._lan_host = lan_host
        self._mapper = mapper
        self._internet = internet
        self._settings = settings
        self._ipv6_host = ipv6_host
        self._lock = threading.Lock()
        self._statuses: dict[str, PublicAccessStatus] = {}
        self._mappings: dict[int, _Mapping] = {}

    @property
    def can_check_from_internet(self) -> bool:
        """Return whether an outside check service is configured."""
        return self._internet is not None

    @property
    def can_open_on_start(self) -> bool:
        """Return whether "open the port when the server starts" can be stored."""
        return self._settings is not None

    def opens_on_start(self, server_id: str) -> bool:
        """Return whether ``server_id``'s port is opened every time it starts; no network use."""
        if self._settings is None:
            return False
        try:
            return self._settings.load_open_on_start(server_id)
        except Exception:
            _logger.warning("Could not read the network settings of %r.", server_id, exc_info=True)
            return False

    def set_open_on_start(self, server_id: str, enabled: bool) -> None:
        """Store whether ``server_id``'s port is opened every time it starts."""
        if self._settings is not None:
            self._settings.save_open_on_start(server_id, enabled)

    def ipv6_address(self, server_id: str) -> ServerAddress | None:
        """Return ``[IPv6]:port`` friends with IPv6 can use, or ``None``; no network use beyond this PC.

        A server bound to one IPv4 address (``server-ip``) does not listen on IPv6, so it has none.
        """
        if self._ipv6_host is None:
            return None
        address = self._addresses.address(server_id)
        port = address.port if address is not None else DEFAULT_PORT
        if address is not None and is_global_ipv6(address.host):
            return address  # bound to this address on purpose
        if address is not None and address.host != self._lan_host():
            return None
        host = self._ipv6_host()
        return ServerAddress(host, port) if host is not None and is_global_ipv6(host) else None

    def status(self, server_id: str) -> PublicAccessStatus | None:
        """Return the last result for ``server_id`` (``None`` before the first attempt); no network use."""
        with self._lock:
            return self._statuses.get(server_id)

    def local_target(self, server_id: str) -> tuple[str | None, int]:
        """Return the LAN address and port the router should forward to; no network use."""
        address = self._addresses.address(server_id)
        port = address.port if address is not None else DEFAULT_PORT
        host = address.host if address is not None and is_lan_address(address.host) else self._lan_host()
        return (host if is_lan_address(host) else None), port

    def open_port(self, server_id: str) -> PublicAccessStatus:
        """Ask the router to forward the server's port; return what happened."""
        lan_host, port = self.local_target(server_id)
        if lan_host is None:
            return self._remember(PublicAccessStatus(server_id, port, None, AccessVerdict.NO_NETWORK))
        router = self._mapper.find_router(lan_host)
        if router is None:
            return self._remember(PublicAccessStatus(server_id, port, lan_host, AccessVerdict.NO_ROUTER))
        try:
            external = self._mapper.external_address(router)
        except PortMappingError:
            _logger.info("The router did not report its internet address.", exc_info=True)
            external = None
        kind = classify_wan_address(external)
        if kind in (WanAddressKind.SHARED, WanAddressKind.PRIVATE):
            return self._remember(
                PublicAccessStatus(server_id, port, lan_host, AccessVerdict.SHARED_ADDRESS, external, router.name)
            )
        try:
            self._forward(router, port, lan_host)
        except PortMappingError as error:
            _logger.warning("The router did not open port %s: %s", port, error)
            return self._remember(
                PublicAccessStatus(server_id, port, lan_host, AccessVerdict.REFUSED, None, router.name, error.reason)
            )
        with self._lock:
            mapping = self._mappings.setdefault(port, _Mapping(router, port, set()))
            mapping.server_ids.add(server_id)
        public = external if kind is WanAddressKind.PUBLIC else None
        _logger.info("Port %s is forwarded to %s by %s.", port, lan_host, router.name)
        return self._remember(PublicAccessStatus(server_id, port, lan_host, AccessVerdict.OPEN, public, router.name))

    def close_port(self, server_id: str) -> None:
        """Stop forwarding the port MCServer opened for ``server_id`` (other servers on that port keep it)."""
        with self._lock:
            status = self._statuses.get(server_id)
            mapping = self._mappings.get(status.port) if status is not None and status.is_open else None
            if mapping is None or mapping.server_ids - {server_id}:
                self._forget(server_id, mapping)
                return
        # A failure leaves the port recorded as open, so closing can be tried again (and on exit).
        self._mapper.remove_mapping(mapping.router, mapping.port)
        with self._lock:
            self._forget(server_id, mapping)
        _logger.info("Port %s is no longer forwarded.", mapping.port)

    def check_from_internet(self, server_id: str) -> ReachabilityResult:
        """Ask the outside service whether the server answers at the public address."""
        internet = self._internet
        if internet is None:
            raise InternetCheckUnavailable("no check service is configured")
        status = self.status(server_id)
        _lan_host, port = self.local_target(server_id)
        host = status.public_host if status is not None and status.is_open and status.public_host else None
        if host is None:
            host = internet.public_address()
        if classify_wan_address(host) is not WanAddressKind.PUBLIC:
            raise InternetCheckUnavailable(f"unexpected public address {host!r}")
        address = ServerAddress(host, port)
        return ReachabilityResult(server_id, address, internet.is_reachable(host, port))

    def close_all(self) -> None:
        """Stop forwarding every port MCServer opened (on exit); failures are logged, never raised."""
        with self._lock:
            mappings = list(self._mappings.values())
            self._mappings.clear()
            self._statuses.clear()
        for mapping in mappings:
            try:
                self._mapper.remove_mapping(mapping.router, mapping.port)
            except Exception:  # exiting: the router may be gone; nothing else to do
                _logger.warning("Could not close port %s on the router.", mapping.port, exc_info=True)

    def _forward(self, router: Router, port: int, lan_host: str) -> None:
        try:
            self._mapper.add_mapping(router, port, lan_host, f"{MAPPING_DESCRIPTION} {port}")
        except PortMappingError as error:
            if error.code != CONFLICT_IN_MAPPING:
                raise
            target = self._mapper.mapping_target(router, port)
            if target != lan_host:
                raise PortMappingError(f"port {port} is already forwarded to {target or 'another device'}", error.code)

    def _forget(self, server_id: str, mapping: _Mapping | None) -> None:
        """Drop ``server_id``'s status and its share of ``mapping`` (call with the lock held)."""
        self._statuses.pop(server_id, None)
        if mapping is None:
            return
        mapping.server_ids.discard(server_id)
        if not mapping.server_ids:
            self._mappings.pop(mapping.port, None)

    def _remember(self, status: PublicAccessStatus) -> PublicAccessStatus:
        with self._lock:
            self._statuses[status.server_id] = status
        return status


__all__ = [
    "AccessVerdict",
    "InternetCheck",
    "InternetCheckUnavailable",
    "NetworkSettingsStore",
    "PortMapper",
    "PortMappingError",
    "PublicAccess",
    "PublicAccessStatus",
    "ReachabilityResult",
    "Router",
]
