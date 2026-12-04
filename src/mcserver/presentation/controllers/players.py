"""Players tab: who is online, whitelist, operators, bans and play-time statistics."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, QTimer, Signal

from mcserver.application.player_stats import PlayerSessions, PlayerStatistics
from mcserver.application.players import PlayerManagement, PlayersOverview
from mcserver.domain.players import PlayerList
from mcserver.presentation.errors import UserMessage, describe_error, error_tone
from mcserver.presentation.workers import BackgroundRunner

COMMAND_SETTLE_MS = 1500
"""After a command, the server writes its list file; read the lists again after this long."""


@dataclass(frozen=True, slots=True)
class PlayersState:
    """What the players view shows."""

    server_id: str | None = None
    overview: PlayersOverview | None = None
    statistics: PlayerStatistics | None = None
    online: tuple[str, ...] = ()
    server_running: bool = False
    loading: bool = False
    busy: bool = False
    message: UserMessage | None = None
    tone: str = "success"

    @property
    def can_change(self) -> bool:
        """Return whether list changes can start now."""
        return self.server_id is not None and self.overview is not None and not self.busy

    @property
    def can_act_on_online(self) -> bool:
        """Return whether online players can be kicked, banned or made operators."""
        return self.can_change and self.server_running


class PlayersController(QObject):
    """Load lists and statistics in the background and run one change at a time."""

    state_changed = Signal(object)  # PlayersState

    def __init__(
        self,
        service: PlayerManagement | None,
        sessions: PlayerSessions | None,
        background: BackgroundRunner,
        parent: QObject | None = None,
    ) -> None:
        """Use ``service`` (``None`` hides the players tab) and ``sessions`` for statistics."""
        super().__init__(parent)
        self._service = service
        self._sessions = sessions
        self._background = background
        self._state = PlayersState()
        self._generation = 0
        self._load_error: UserMessage | None = None
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(COMMAND_SETTLE_MS)
        self._settle.timeout.connect(self.refresh)

    @property
    def available(self) -> bool:
        """Return whether the players tab is shown."""
        return self._service is not None

    @property
    def state(self) -> PlayersState:
        """Return the current state."""
        return self._state

    @property
    def busy(self) -> bool:
        """Return whether a change is running."""
        return self._state.busy

    def show_server(self, server_id: str | None) -> None:
        """Show ``server_id``'s players."""
        if server_id == self._state.server_id:
            return
        self._publish(PlayersState(server_id=server_id, server_running=False, busy=self._state.busy))
        self.refresh()

    def set_active_server(self, active_server_id: str | None) -> None:
        """Track whether the shown server is the active one; read the lists again when that changes."""
        running = active_server_id is not None and active_server_id == self._state.server_id
        if running != self._state.server_running:
            self._publish(
                replace(self._state, server_running=running, online=() if not running else self._state.online)
            )
            self.refresh()

    def set_online(self, players: tuple[str, ...]) -> None:
        """Show who is online now (from the activity read out of the console)."""
        if players != self._state.online:
            self._publish(replace(self._state, online=players))

    def refresh(self) -> None:
        """Read the lists and statistics again in the background."""
        service, sessions, server_id = self._service, self._sessions, self._state.server_id
        if service is None or server_id is None:
            return
        self._generation += 1
        generation = self._generation
        running = self._state.server_running
        self._publish(replace(self._state, loading=True))

        def load() -> tuple[PlayersOverview, PlayerStatistics | None]:
            statistics = sessions.statistics(server_id, running) if sessions is not None else None
            return service.overview(server_id), statistics

        self._background.run(
            load,
            lambda result: self._loaded(generation, server_id, result),
            lambda error: self._load_failed(generation, server_id, error),
        )

    def add(self, kind: PlayerList, name: str, reason: str = "") -> None:
        """Whitelist, make operator or ban ``name``."""
        self._run(
            lambda service, server_id: service.add(server_id, kind, name, reason),
            UserMessage(f"players.done.add.{kind.value}", {"name": name}),
        )

    def remove(self, kind: PlayerList, name: str) -> None:
        """Take ``name`` off a list."""
        self._run(
            lambda service, server_id: service.remove(server_id, kind, name),
            UserMessage(f"players.done.remove.{kind.value}", {"name": name}),
        )

    def kick(self, name: str, reason: str = "") -> None:
        """Disconnect ``name``."""
        self._run(
            lambda service, server_id: service.kick(server_id, name, reason),
            UserMessage("players.done.kick", {"name": name}),
        )

    def set_whitelist(self, enabled: bool) -> None:
        """Turn the whitelist on or off."""
        key = "players.done.whitelist_on" if enabled else "players.done.whitelist_off"
        self._run(lambda service, server_id: service.set_whitelist(server_id, enabled), UserMessage(key))

    def _run(self, action: Callable[[PlayerManagement, str], None], success: UserMessage) -> None:
        service, server_id = self._service, self._state.server_id
        if service is None or server_id is None or not self._state.can_change:
            return
        sent_as_command = self._state.server_running
        self._publish(replace(self._state, busy=True, message=None))

        def done(_result: object) -> None:
            self._publish(replace(self._state, busy=False, message=success, tone="success"))
            if sent_as_command:
                self._settle.start()  # the server writes its file a moment later
            else:
                self.refresh()

        def failed(error: BaseException) -> None:
            self._publish(replace(self._state, busy=False, message=describe_error(error), tone=error_tone(error)))
            self.refresh()

        self._background.run(lambda: action(service, server_id), done, failed)

    def _loaded(self, generation: int, server_id: str, result: tuple[PlayersOverview, PlayerStatistics | None]) -> None:
        if generation != self._generation or server_id != self._state.server_id:
            return
        overview, statistics = result
        state = replace(self._state, overview=overview, statistics=statistics, loading=False)
        if state.message is not None and state.message is self._load_error:
            state = replace(state, message=None)  # the lists could not be read before; now they could
        self._load_error = None
        self._publish(state)

    def _load_failed(self, generation: int, server_id: str, error: BaseException) -> None:
        if generation != self._generation or server_id != self._state.server_id:
            return
        self._load_error = describe_error(error)
        self._publish(replace(self._state, loading=False, message=self._load_error, tone="error"))

    def _publish(self, state: PlayersState) -> None:
        self._state = state
        self.state_changed.emit(state)


__all__ = ["COMMAND_SETTLE_MS", "PlayersController", "PlayersState"]
