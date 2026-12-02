"""Network tab: the LAN address, opening the port on the router and checking it from the internet."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal

from mcserver.application.public_access import PublicAccess, PublicAccessStatus, ReachabilityResult
from mcserver.presentation.errors import UserMessage, describe_error
from mcserver.presentation.workers import BackgroundRunner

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
        self._state = NetworkState(can_check_from_internet=can_check)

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
            self._publish(replace(self._state, lan_host=None, status=None))
            return
        lan_host, port = service.local_target(server_id)
        self._publish(replace(self._state, lan_host=lan_host, port=port, status=service.status(server_id)))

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
