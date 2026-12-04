"""Files tab: logs and crash reports to read, config files to edit."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal

from mcserver.application.server_text_files import ConfigText, LogText, ServerTextFiles, TextFile
from mcserver.presentation.errors import UserMessage, describe_error
from mcserver.presentation.workers import BackgroundRunner


@dataclass(frozen=True, slots=True)
class FilesState:
    """What the files view shows."""

    server_id: str | None = None
    logs: tuple[TextFile, ...] = ()
    configs: tuple[TextFile, ...] = ()
    log: LogText | None = None
    config: ConfigText | None = None
    server_active: bool = False
    loading: bool = False
    busy: bool = False
    message: UserMessage | None = None
    tone: str = "success"
    config_generation: int = 0
    """Grows each time a config is (re)loaded, so the view replaces the editor text only then."""

    @property
    def can_save(self) -> bool:
        """Return whether the open config can be saved (the server must be stopped)."""
        return self.config is not None and not self.server_active and not self.busy


class FilesController(QObject):
    """Read lists and files in the background; save one config at a time."""

    state_changed = Signal(object)  # FilesState

    def __init__(
        self, service: ServerTextFiles | None, background: BackgroundRunner, parent: QObject | None = None
    ) -> None:
        """Use ``service`` (``None`` hides the files tab)."""
        super().__init__(parent)
        self._service = service
        self._background = background
        self._state = FilesState()
        self._generation = 0

    @property
    def available(self) -> bool:
        """Return whether the files tab is shown."""
        return self._service is not None

    @property
    def state(self) -> FilesState:
        """Return the current state."""
        return self._state

    @property
    def busy(self) -> bool:
        """Return whether a save is running."""
        return self._state.busy

    def show_server(self, server_id: str | None) -> None:
        """Show ``server_id``'s files."""
        if server_id == self._state.server_id:
            return
        self._publish(FilesState(server_id=server_id, server_active=False))
        self.refresh()

    def set_active_server(self, active_server_id: str | None) -> None:
        """Track whether the shown server runs (configs can only be saved while it is stopped)."""
        active = active_server_id is not None and active_server_id == self._state.server_id
        if active != self._state.server_active:
            self._publish(replace(self._state, server_active=active))

    def refresh(self) -> None:
        """Read both lists again."""
        service, server_id = self._service, self._state.server_id
        if service is None or server_id is None:
            return
        self._generation += 1
        generation = self._generation
        self._publish(replace(self._state, loading=True))
        self._background.run(
            lambda: (service.logs(server_id), service.configs(server_id)),
            lambda result: self._listed(generation, server_id, result),
            lambda error: self._failed(server_id, error),
        )

    def open_log(self, entry: TextFile) -> None:
        """Show a log or crash report."""
        self._read(lambda service, server_id: service.read_log(server_id, entry), "log")

    def open_config(self, name: str) -> None:
        """Open a config file in the editor."""
        self._read(lambda service, server_id: service.read_config(server_id, name), "config")

    def save_config(self, text: str) -> None:
        """Save the editor's text into the open config file."""
        service, server_id, config = self._service, self._state.server_id, self._state.config
        if service is None or server_id is None or config is None or not self._state.can_save:
            return
        self._publish(replace(self._state, busy=True, message=None))

        def done(version: object) -> None:
            saved = ConfigText(config.name, text, version)  # type: ignore[arg-type]
            self._publish(
                replace(
                    self._state,
                    busy=False,
                    config=saved,
                    message=UserMessage("files.saved", {"name": config.name}),
                    tone="success",
                )
            )

        def failed(error: BaseException) -> None:
            self._publish(replace(self._state, busy=False, message=describe_error(error), tone="error"))

        self._background.run(lambda: service.save_config(server_id, config.name, text, config.version), done, failed)

    def _read(self, action: Callable[[ServerTextFiles, str], object], slot: str) -> None:
        service, server_id = self._service, self._state.server_id
        if service is None or server_id is None:
            return
        self._publish(replace(self._state, loading=True, message=None))

        def done(result: object) -> None:
            if server_id != self._state.server_id:
                return
            if slot == "log":
                self._publish(replace(self._state, loading=False, log=result))  # type: ignore[arg-type]
            else:
                self._publish(
                    replace(
                        self._state,
                        loading=False,
                        config=result,  # type: ignore[arg-type]
                        config_generation=self._state.config_generation + 1,
                    )
                )

        self._background.run(lambda: action(service, server_id), done, lambda error: self._failed(server_id, error))

    def _listed(
        self, generation: int, server_id: str, result: tuple[tuple[TextFile, ...], tuple[TextFile, ...]]
    ) -> None:
        if generation != self._generation or server_id != self._state.server_id:
            return
        logs, configs = result
        self._publish(replace(self._state, logs=logs, configs=configs, loading=False))

    def _failed(self, server_id: str, error: BaseException) -> None:
        if server_id == self._state.server_id:
            self._publish(replace(self._state, loading=False, message=describe_error(error), tone="error"))

    def _publish(self, state: FilesState) -> None:
        self._state = state
        self.state_changed.emit(state)


__all__ = ["FilesController", "FilesState"]
