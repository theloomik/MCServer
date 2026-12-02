"""Per-server data MCServer keeps: the server folder of an identifier and ``.mcserver/`` inside it."""

from __future__ import annotations

import os
from pathlib import Path

from mcserver.application.ports import ServerConfigurationRepository

DATA_DIRECTORY = ".mcserver"
"""MCServer's own files inside a server folder (never part of a backup)."""


class ServerFolders:
    """Map server identifiers to their folders inside the servers root."""

    def __init__(self, servers_directory: Path, repository: ServerConfigurationRepository) -> None:
        """Look directories up through ``repository``."""
        self._root = servers_directory.resolve()
        self._repository = repository

    def folder(self, server_id: str) -> Path:
        """Return the folder of ``server_id``; raise ``LookupError`` when it is unknown or outside the root."""
        path = (self._root / self._repository.get(server_id).directory).resolve()
        if path.parent != self._root:
            raise LookupError(f"The folder of '{server_id}' resolves outside the servers root.")
        return path

    def data_folder(self, server_id: str) -> Path:
        """Return ``<server folder>/.mcserver`` (not created here)."""
        return self.folder(server_id) / DATA_DIRECTORY


def write_atomic(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a temporary file and ``os.replace``."""
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


__all__ = ["DATA_DIRECTORY", "ServerFolders", "write_atomic"]
