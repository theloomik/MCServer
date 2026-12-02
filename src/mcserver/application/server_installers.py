"""Servers whose download is an installer: it runs once in the new server folder (NeoForge, ADR 0011)."""

from __future__ import annotations

from typing import Protocol

from mcserver.application.progress import CancelToken


class ServerInstallFailed(RuntimeError):
    """The installer did not finish; its output is kept in ``.mcserver/install.log``."""

    def __init__(self, reason: str) -> None:
        """Explain what failed."""
        self.reason = reason
        super().__init__(reason)


class ServerInstaller(Protocol):
    """Run a server installer inside a server folder."""

    def install(
        self, directory: str, installer_jar: str, minecraft_version: str | None, cancel: CancelToken | None = None
    ) -> str:
        """Install the server into ``directory`` (a folder name); return the launch arguments file it made.

        The returned path is relative to the server folder, with ``/``. Raise ``ServerInstallFailed``.
        """


__all__ = ["ServerInstallFailed", "ServerInstaller"]
