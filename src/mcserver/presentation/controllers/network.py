"""Network tab: the LAN and IPv6 addresses, opening the port on the router (also on start) and checking it."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal

from mcserver.application.public_access import PublicAccess, PublicAccessStatus, ReachabilityResult
from mcserver.application.server_address import ServerAddress
from mcserver.presentation.errors import UserMessage, describe_error
from mcserver.presentation.workers import BackgroundRunner

_logger = logging.getLogger(__name__)

TUNNEL_URL = "https://playit.gg/download"
"""Where the tunnel recommendation points (a free tunnel that works without opening ports)."""


@dataclass(frozen=True, slots=True)
class NetworkState:
    """What the network view shows."""

    server_id: str | None = None
    lan_host: str | None = None
    port: int = 25565
    status: PublicAccessStatus | None = None
    reachability: ReachabilityResult | None = None
    server_active: bool = False
    can_check_from_internet: bool = False
    ipv6: ServerAddress | None = None
    """``[IPv6]:port`` for friends with IPv6, when this PC has a public IPv6 address."""
    can_open_on_start: bool = False
    open_on_start: bool = False
    """The port is opened every time this server starts."""
    working: str | None = None
    """The running step (``open``, ``close`` or ``check``), or ``None``."""
    message: UserMessage | None = None
    """The outcome of the last step that is not part of ``status``: a failure, or a closed port."""
    tone: str = "error"

    @property
    def busy(self) -> bool:
        """Return whether a step is running."""
        return self.working is not None

    @property
    def can_open(self) -> bool:
        """Return whether the port can be opened now."""
        return self.server_id is not None and self.lan_host is not None and not self.busy

    @property
    def can_close(self) -> bool:
        """Return whether MCServer has the port open and can close it."""
        return self.status is not None and self.status.is_open and not self.busy

    @property
    def can_check(self) -> bool:
        """Return whether a check from the internet can start (the server must be running)."""
        return self.can_check_from_internet and self.server_id is not None and self.server_active and not self.busy


class NetworkController(QObject):
    """Run router and internet steps in the background, one at a time."""

    state_changed = Signal(object)  # NetworkState

    def __init__(
        self, service: PublicAccess | None, background: BackgroundRunner, parent: QObject | None = None
    ) -> None:
        """Use ``service`` (``None`` hides the network tab)."""
        super().__init__(parent)
        self._service = service
        self._background = background
        can_check = service is not None and service.can_check_from_internet
        on_start = service is not None and service.can_open_on_start
        self._state = NetworkState(can_check_from_internet=can_check, can_open_on_start=on_start)

    @property
    def available(self) -> bool:
        """Return whether the network tab is shown."""
        return self._service is not None

    @property
    def state(self) -> NetworkState:
        """Return the current state."""
        return self._state

    @property
    def busy(self) -> bool:
        """Return whether a router or internet step is running."""
        return self._state.busy

    def show_server(self, server_id: str | None) -> None:
        """Show ``server_id``: its address and what is known from earlier steps (no network use)."""
        if server_id == self._state.server_id:
            return
        self._publish(replace(self._state, server_id=server_id, reachability=None, message=None))
        self.refresh()

    def set_active_server(self, active_server_id: str | None) -> None:
        """Track whether the shown server is starting or running (checks need it running)."""
        active = active_server_id is not None and active_server_id == self._state.server_id
        if active != self._state.server_active:
            self._publish(replace(self._state, server_active=active))

    def refresh(self) -> None:
        """Read the LAN address and port again (after ``server.properties`` changed)."""
        service, server_id = self._service, self._state.server_id
        if service is None or server_id is None:
            self._publish(replace(self._state, lan_host=None, status=None, ipv6=None, open_on_start=False))
            return
        lan_host, port = service.local_target(server_id)
        try:
            ipv6 = service.ipv6_address(server_id)
        except Exception:
            _logger.warning("Could not read this PC's IPv6 address.", exc_info=True)
            ipv6 = None
        self._publish(
            replace(
                self._state,
                lan_host=lan_host,
                port=port,
                status=service.status(server_id),
                ipv6=ipv6,
                open_on_start=service.opens_on_start(server_id),
            )
        )

    def set_open_on_start(self, enabled: bool) -> None:
        """Remember whether the shown server's port opens when it starts; opens it now when it runs."""
        service, server_id = self._service, self._state.server_id
        if service is None or server_id is None:
            return
        try:
            service.set_open_on_start(server_id, enabled)
        except Exception as error:
            self._publish(replace(self._state, message=describe_error(error), tone="error"))
            return
        self._publish(replace(self._state, open_on_start=enabled, message=None))
        status = self._state.status
        if enabled and self._state.server_active and not (status is not None and status.is_open):
            self.open_port()

    def server_started(self, server_id: str) -> None:
        """Open ``server_id``'s port when it is set to open on start (a server just started)."""
        service = self._service
        if service is None or not service.opens_on_start(server_id):
            return
        status = service.status(server_id)
        if status is not None and status.is_open:
            return
        if server_id == self._state.server_id:
            self.open_port()
            return
        # Another server than the one shown: open quietly; its tab shows the result when selected.
        self._background.run(
            lambda: service.open_port(server_id),
            lambda _result: None,
            lambda error: _logger.warning("Could not open the port of %r on start: %s", server_id, error),
        )

    def open_port(self) -> None:
        """Ask the router to forward the server port."""
        self._run("open", self._state.can_open, lambda service, server_id: service.open_port(server_id))

    def close_port(self) -> None:
        """Stop forwarding the port MCServer opened."""
        self._run("close", self._state.can_close, lambda service, server_id: service.close_port(server_id))

    def check_from_internet(self) -> None:
        """Ask the outside service whether the server can be reached."""
        self._run("check", self._state.can_check, lambda service, server_id: service.check_from_internet(server_id))

    def _run(self, step: str, allowed: bool, action: Callable[[PublicAccess, str], object]) -> None:
        service, server_id = self._service, self._state.server_id
        if service is None or server_id is None or not allowed:
            return
        self._publish(replace(self._state, working=step, message=None))
        self._background.run(
            lambda: action(service, server_id),
            lambda result: self._finished(server_id, step, result),
            lambda error: self._failed(server_id, error),
        )

    def _finished(self, server_id: str, step: str, result: object) -> None:
        state = replace(self._state, working=None)
        if server_id == state.server_id and self._service is not None:
            reachability = result if step == "check" and isinstance(result, ReachabilityResult) else None
            message = UserMessage("network.status.closed", {"port": state.port}) if step == "close" else None
            state = replace(
                state,
                status=self._service.status(server_id),
                reachability=reachability,
                message=message,
                tone="success",
            )
        self._publish(state)

    def _failed(self, server_id: str, error: BaseException) -> None:
        state = replace(self._state, working=None)
        if server_id == state.server_id and self._service is not None:
            state = replace(state, status=self._service.status(server_id), message=describe_error(error), tone="error")
        self._publish(state)

    def _publish(self, state: NetworkState) -> None:
        self._state = state
        self.state_changed.emit(state)


__all__ = ["TUNNEL_URL", "NetworkController", "NetworkState"]
