"""Network choices of a server in ``<server>/.mcserver/network.json`` (2.1)."""

from __future__ import annotations

import json
import logging

from mcserver.infrastructure.server_data import ServerFolders, write_atomic

_logger = logging.getLogger(__name__)

NETWORK_FILE = "network.json"
FORMAT_VERSION = 1


class FileNetworkSettings:
    """``NetworkSettingsStore`` in each server's ``.mcserver`` folder."""

    def __init__(self, folders: ServerFolders) -> None:
        """Find server folders through ``folders``."""
        self._folders = folders

    def load_open_on_start(self, server_id: str) -> bool:
        """Return the stored choice; a missing or damaged file means off (logged)."""
        path = self._folders.data_folder(server_id) / NETWORK_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return False
        except (OSError, ValueError):
            _logger.warning("Ignoring the unreadable network settings %s.", path)
            return False
        return isinstance(data, dict) and data.get("open_port_on_start") is True

    def save_open_on_start(self, server_id: str, enabled: bool) -> None:
        """Write the choice atomically."""
        folder = self._folders.data_folder(server_id)
        folder.mkdir(exist_ok=True)
        payload = {"format_version": FORMAT_VERSION, "open_port_on_start": enabled}
        write_atomic(folder / NETWORK_FILE, json.dumps(payload, indent=2) + "\n")


__all__ = ["FileNetworkSettings"]
