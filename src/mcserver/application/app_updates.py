"""Newer versions of MCServer itself: look on GitHub once a day, download and verify the installer (2.1).

Only the latest published (non-draft, non-pre-release) release counts. The installer is downloaded
only when the user asks, and kept only if it matches the SHA-256 GitHub lists for the release file;
without that checksum MCServer offers the release page instead of installing.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from mcserver.application.progress import CancelToken, ProgressReporter
from mcserver.application.settings import SettingsService

_logger = logging.getLogger(__name__)

CHECK_EVERY = timedelta(hours=24)
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


class AppUpdateUnavailable(RuntimeError):
    """GitHub could not be asked, or the release could not be downloaded or verified."""

    def __init__(self, reason: str) -> None:
        """Explain what failed."""
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class AppRelease:
    """The latest published MCServer release."""

    version: str
    page_url: str
    installer_name: str | None = None
    installer_url: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None

    @property
    def installable(self) -> bool:
        """Return whether the installer can be downloaded and verified."""
        return bool(self.installer_url and self.installer_name and self.sha256)


class ReleaseSource(Protocol):
    """Where releases are published."""

    def latest(self) -> AppRelease:
        """Return the latest release; raise ``AppUpdateUnavailable``."""

    def download(self, release: AppRelease, progress: ProgressReporter | None, cancel: CancelToken | None) -> str:
        """Download and verify the installer; return its path. Raise ``AppUpdateUnavailable``."""


def parse_version(text: str) -> tuple[int, int, int] | None:
    """Return ``(major, minor, patch)`` of ``2.1.0`` or ``v2.1.0``; anything else is ``None``."""
    match = _VERSION.match(text.strip())
    return (int(match.group(1)), int(match.group(2)), int(match.group(3))) if match else None


class AppUpdates:
    """Decide when to look, compare versions and fetch the installer."""

    def __init__(
        self,
        source: ReleaseSource,
        current_version: str,
        settings: SettingsService,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """Compare against ``current_version``; remember the last check in ``settings``."""
        self._source = source
        self._current = current_version
        self._settings = settings
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    @property
    def current_version(self) -> str:
        """Return the running version."""
        return self._current

    def due(self) -> bool:
        """Return whether the daily automatic check should run now."""
        settings = self._settings.current
        if not settings.check_for_updates:
            return False
        if settings.last_update_check is None:
            return True
        try:
            last = datetime.fromisoformat(settings.last_update_check)
        except ValueError:
            return True
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        return self._clock() - last >= CHECK_EVERY

    def check(self) -> AppRelease | None:
        """Ask for the latest release; return it when it is newer than this MCServer."""
        release = self._source.latest()
        try:
            self._settings.update(last_update_check=self._clock().isoformat(timespec="seconds"))
        except Exception:  # remembering the time is a convenience; the answer still counts
            _logger.warning("Could not remember when MCServer last looked for updates.", exc_info=True)
        latest, current = parse_version(release.version), parse_version(self._current)
        if latest is None or current is None or latest <= current:
            return None
        return release

    def download(
        self, release: AppRelease, progress: ProgressReporter | None = None, cancel: CancelToken | None = None
    ) -> str:
        """Download the verified installer of ``release``."""
        if not release.installable:
            raise AppUpdateUnavailable("this release has no verifiable installer")
        return self._source.download(release, progress, cancel)


__all__ = ["CHECK_EVERY", "AppRelease", "AppUpdateUnavailable", "AppUpdates", "ReleaseSource", "parse_version"]
