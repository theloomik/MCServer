"""Newer builds of a Paper or Purpur server: notice them and update safely (server JAR updates).

A Paper or Purpur file name carries its build (``paper-1.21.4-232.jar``, ``purpur-26.3-2661.jar``),
so a newer build is a different file name for the same Minecraft version. Updating makes a
backup first, downloads and verifies the new file, copies it next to the old one and switches
the server to it; the old JAR stays in the folder, so switching back is one choice in **Edit**.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from mcserver.application.backups import BackupKind, BackupService
from mcserver.application.errors import ServerIsRunning
from mcserver.application.progress import CancelToken, ProgressReporter
from mcserver.application.server_catalog import ServerDownload, ServerJarCatalog, ServerType
from mcserver.application.server_management import ServerManagement
from mcserver.domain.server_configuration import ServerConfiguration

UPDATABLE_TYPES = (ServerType.PAPER, ServerType.PURPUR)
JarInstaller = Callable[[str, str, str], None]
"""Copy ``source`` into server folder ``directory`` as ``jar_file`` (never overwriting)."""


@dataclass(frozen=True, slots=True)
class JarUpdate:
    """A newer build for one server."""

    server_id: str
    current_file: str
    download: ServerDownload


class JarUpdates:
    """Look for and install newer builds of the same Minecraft version."""

    def __init__(
        self,
        management: ServerManagement,
        catalog: ServerJarCatalog,
        backups: BackupService,
        install_jar: JarInstaller,
        active_server: Callable[[], str | None],
    ) -> None:
        """Use ``catalog`` for builds, ``backups`` for the safety copy and ``install_jar`` for the file."""
        self._management = management
        self._catalog = catalog
        self._backups = backups
        self._install_jar = install_jar
        self._active_server = active_server

    @staticmethod
    def can_update(configuration: ServerConfiguration) -> bool:
        """Return whether MCServer knows how to look for newer builds of this server."""
        return (
            configuration.server_type in {server_type.value for server_type in UPDATABLE_TYPES}
            and bool(configuration.minecraft_version)
            and configuration.launch_arguments_file is None
        )

    def check(self, server_id: str) -> JarUpdate | None:
        """Return the newer build of the server's Minecraft version, or ``None`` (asks the publisher's API)."""
        configuration = self._management.get_server(server_id)
        if not self.can_update(configuration):
            return None
        download = self._catalog.resolve(
            ServerType(configuration.server_type or ""), configuration.minecraft_version or ""
        )
        if download.file_name == configuration.jar_file or not download.stable:
            return None
        return JarUpdate(server_id, configuration.jar_file, download)

    def apply(
        self, update: JarUpdate, progress: ProgressReporter | None = None, cancel: CancelToken | None = None
    ) -> ServerConfiguration:
        """Back up the stopped server, download the new build and switch the server to it."""
        server_id = update.server_id
        if self._active_server() == server_id:
            raise ServerIsRunning(server_id)
        configuration = self._management.get_server(server_id)
        self._backups.create(
            server_id, f"before updating to {update.download.file_name}", progress, BackupKind.MANUAL, cancel
        )
        source = self._catalog.download(update.download, progress, cancel)
        self._install_jar(configuration.directory, update.download.file_name, source)
        return self._management.update_server(server_id, jar_file=update.download.file_name)


__all__ = ["UPDATABLE_TYPES", "JarUpdate", "JarUpdates"]
