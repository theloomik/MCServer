"""Newer Paper and Purpur builds: look once per server and session, update after the user agrees."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from mcserver.application.jar_updates import JarUpdate, JarUpdates
from mcserver.domain.server_configuration import ServerConfiguration
from mcserver.presentation.errors import UserMessage, describe_error, error_tone
from mcserver.presentation.workers import BackgroundRunner

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class UpdateState:
    """What the dashboard shows about the selected server's build."""

    server_id: str | None = None
    update: JarUpdate | None = None
    busy: bool = False


class JarUpdatesController(QObject):
    """Check in the background; apply one update at a time."""

    state_changed = Signal(object)  # UpdateState
    finished = Signal(object, str)  # UserMessage, tone
    updated = Signal(object)  # ServerConfiguration

    def __init__(self, service: JarUpdates | None, background: BackgroundRunner, parent: QObject | None = None) -> None:
        """Use ``service`` (``None``: no update checks)."""
        super().__init__(parent)
        self._service = service
        self._background = background
        self._state = UpdateState()
        self._found: dict[str, JarUpdate | None] = {}

    @property
    def state(self) -> UpdateState:
        """Return the current state."""
        return self._state

    @property
    def busy(self) -> bool:
        """Return whether an update is being installed."""
        return self._state.busy

    def show_server(self, configuration: ServerConfiguration | None) -> None:
        """Show what is known for ``configuration``; look for a newer build the first time."""
        service = self._service
        server_id = configuration.server_id if configuration is not None else None
        self._publish(UpdateState(server_id, self._found.get(server_id or ""), self._state.busy))
        if service is None or configuration is None or server_id in self._found:
            return
        if not service.can_update(configuration):
            self._found[configuration.server_id] = None
            return
        self._found[configuration.server_id] = None  # checked once per session, also when it fails

        def found(update: JarUpdate | None) -> None:
            self._found[configuration.server_id] = update
            if self._state.server_id == configuration.server_id:
                self._publish(UpdateState(configuration.server_id, update, self._state.busy))

        def failed(error: BaseException) -> None:
            _logger.info("Could not look for a newer build of %s: %s", configuration.server_id, error)

        self._background.run(lambda: service.check(configuration.server_id), found, failed)

    def apply(self) -> None:
        """Install the shown update (the caller asked the user first)."""
        service, update = self._service, self._state.update
        if service is None or update is None or self._state.busy:
            return
        self._publish(UpdateState(self._state.server_id, update, True))

        def done(configuration: ServerConfiguration) -> None:
            self._found[update.server_id] = None
            self._publish(UpdateState(self._state.server_id, self._found.get(self._state.server_id or ""), False))
            self.updated.emit(configuration)
            self.finished.emit(
                UserMessage("updates.done", {"server_id": update.server_id, "file": update.download.file_name}),
                "success",
            )

        def failed(error: BaseException) -> None:
            self._publish(UpdateState(self._state.server_id, self._state.update, False))
            self.finished.emit(describe_error(error), error_tone(error))

        self._background.run(lambda: service.apply(update), done, failed)

    def _publish(self, state: UpdateState) -> None:
        self._state = state
        self.state_changed.emit(state)


__all__ = ["JarUpdatesController", "UpdateState"]
