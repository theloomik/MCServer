"""Newer MCServer versions: the daily check, a check on request, and downloading the installer (2.1)."""

from __future__ import annotations

from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal

from mcserver.application.app_updates import AppRelease, AppUpdates
from mcserver.application.progress import CancelToken
from mcserver.presentation.errors import UserMessage, describe_error
from mcserver.presentation.workers import BackgroundRunner


@dataclass(frozen=True, slots=True)
class AppUpdateState:
    """What Settings shows about MCServer's own version."""

    checking: bool = False
    downloading: bool = False
    checked: bool = False
    """A check finished in this session."""
    release: AppRelease | None = None
    """A newer release, if one was found."""
    installer: str | None = None
    """The downloaded, verified installer."""
    error: UserMessage | None = None

    @property
    def busy(self) -> bool:
        """Return whether a check or download runs."""
        return self.checking or self.downloading


class AppUpdatesController(QObject):
    """Run checks and the download in the background."""

    state_changed = Signal(object)  # AppUpdateState
    found = Signal(object)  # AppRelease, from the automatic check
    downloaded = Signal(str)  # installer path

    def __init__(self, service: AppUpdates | None, background: BackgroundRunner, parent: QObject | None = None) -> None:
        """Use ``service`` (``None``: updates are not offered)."""
        super().__init__(parent)
        self._service = service
        self._background = background
        self._state = AppUpdateState()
        self._cancel: CancelToken | None = None

    @property
    def available(self) -> bool:
        """Return whether MCServer can look for updates."""
        return self._service is not None

    @property
    def state(self) -> AppUpdateState:
        """Return the current state."""
        return self._state

    @property
    def busy(self) -> bool:
        """Return whether a check or download runs."""
        return self._state.busy

    @property
    def current_version(self) -> str:
        """Return the running version."""
        return self._service.current_version if self._service is not None else ""

    def check_if_due(self) -> bool:
        """Start the daily check when it is due; return whether it started."""
        if self._service is None or not self._service.due():
            return False
        self.check(announce=True)
        return True

    def check(self, announce: bool = False) -> None:
        """Ask GitHub now; with ``announce`` a newer release is also announced through ``found``."""
        service = self._service
        if service is None or self._state.busy:
            return
        self._publish(replace(self._state, checking=True, error=None))

        def done(release: AppRelease | None) -> None:
            self._publish(replace(self._state, checking=False, checked=True, release=release))
            if release is not None and announce:
                self.found.emit(release)

        def failed(error: BaseException) -> None:
            self._publish(replace(self._state, checking=False, checked=True, error=describe_error(error)))

        self._background.run(service.check, done, failed)

    def download(self) -> None:
        """Download and verify the newer release's installer."""
        service, release = self._service, self._state.release
        if service is None or release is None or self._state.busy:
            return
        self._cancel = CancelToken()
        cancel = self._cancel
        self._publish(replace(self._state, downloading=True, error=None))

        def done(path: str) -> None:
            self._publish(replace(self._state, downloading=False, installer=path))
            self.downloaded.emit(path)

        def failed(error: BaseException) -> None:
            self._publish(replace(self._state, downloading=False, error=describe_error(error)))

        self._background.run(lambda: service.download(release, None, cancel), done, failed)

    def cancel(self) -> None:
        """Stop a running download."""
        if self._cancel is not None and self._state.downloading:
            self._cancel.cancel()

    def _publish(self, state: AppUpdateState) -> None:
        self._state = state
        self.state_changed.emit(state)


__all__ = ["AppUpdateState", "AppUpdatesController"]
