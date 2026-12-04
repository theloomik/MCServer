"""Logs, crash reports and config files of a server, read and (configs only) edited as text.

Logs and crash reports are read-only. Config files are saved only while the server is stopped
(a running server would overwrite them or ignore the change), after the previous content was
copied to ``<file>.bak``, and only if nobody changed the file since it was opened.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from mcserver.application.errors import ServerIsRunning
from mcserver.domain.diagnostics import FailureHint, diagnose

MAX_READ_BYTES = 2_000_000
"""Longer logs show their last part."""
MAX_CONFIG_BYTES = 1_000_000
CRLF = "\r\n"
LF = "\n"


class TextFileKind(str, Enum):
    """What a listed file is."""

    LOG = "log"
    CRASH_REPORT = "crash_report"
    CONFIG = "config"


@dataclass(frozen=True, slots=True)
class TextFile:
    """One listed file; ``name`` is its path inside the server folder, with ``/``."""

    name: str
    kind: TextFileKind
    size_bytes: int
    modified_at: float
    """POSIX time."""


@dataclass(frozen=True, slots=True)
class FileVersion:
    """What a file looked like when it was read: a save is refused if it changed since."""

    modified_ns: int
    size_bytes: int


@dataclass(frozen=True, slots=True)
class LogText:
    """A log or crash report to show."""

    name: str
    text: str
    truncated: bool
    """Only the last ``MAX_READ_BYTES`` are shown."""
    hint: FailureHint | None = None
    description: str = ""
    """A crash report's own ``Description:`` line."""


@dataclass(frozen=True, slots=True)
class ConfigText:
    """A config file opened for editing."""

    name: str
    text: str
    version: FileVersion


class ConfigChangedOnDisk(RuntimeError):
    """The file changed after it was opened (the server or another program wrote it)."""

    def __init__(self, name: str) -> None:
        """Describe the file."""
        self.name = name
        super().__init__(f"{name} changed after it was opened.")


class UnsupportedTextFile(ValueError):
    """The file cannot be shown or edited here (too large, not text, or not one MCServer lists)."""

    def __init__(self, name: str, reason: str) -> None:
        """Describe the file and why."""
        self.name = name
        self.reason = reason
        super().__init__(f"{name}: {reason}")


class TextFileStore(Protocol):
    """The files inside a server folder."""

    def list_files(self, server_id: str, kind: TextFileKind) -> tuple[TextFile, ...]:
        """Return the files of ``kind``."""

    def read_bytes(self, server_id: str, name: str, kind: TextFileKind, limit: int) -> tuple[bytes, bool]:
        """Return up to the last ``limit`` bytes of a listed file (decompressed) and whether it was cut."""

    def version(self, server_id: str, name: str) -> FileVersion:
        """Return the current version of a config file."""

    def write_config(self, server_id: str, name: str, text: str) -> None:
        """Copy the current file to ``<name>.bak`` and replace it with ``text`` atomically."""


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def crash_description(text: str) -> str:
    """Return the ``Description:`` line of a crash report, if any."""
    for line in text.splitlines()[:40]:
        if line.startswith("Description:"):
            return line.removeprefix("Description:").strip()
    return ""


class ServerTextFiles:
    """List, read and edit a server's text files."""

    def __init__(self, store: TextFileStore, active_server: Callable[[], str | None]) -> None:
        """Use ``store``; ``active_server`` tells which server must not have its configs changed."""
        self._store = store
        self._active_server = active_server

    def logs(self, server_id: str) -> tuple[TextFile, ...]:
        """Return crash reports and logs, newest first."""
        files = self._store.list_files(server_id, TextFileKind.CRASH_REPORT) + self._store.list_files(
            server_id, TextFileKind.LOG
        )
        return tuple(sorted(files, key=lambda item: item.modified_at, reverse=True))

    def configs(self, server_id: str) -> tuple[TextFile, ...]:
        """Return the editable config files, by name."""
        return tuple(sorted(self._store.list_files(server_id, TextFileKind.CONFIG), key=lambda item: item.name))

    def read_log(self, server_id: str, entry: TextFile) -> LogText:
        """Return a log or crash report, with the known cause of a crash when there is one."""
        data, truncated = self._store.read_bytes(server_id, entry.name, entry.kind, MAX_READ_BYTES)
        text = _decode(data)
        lines = text.splitlines()
        found = diagnose(lines[-400:])
        hint = None if found is FailureHint.UNKNOWN else found
        description = crash_description(text) if entry.kind is TextFileKind.CRASH_REPORT else ""
        return LogText(entry.name, text, truncated, hint, description)

    def read_config(self, server_id: str, name: str) -> ConfigText:
        """Open a config file for editing."""
        version = self._store.version(server_id, name)
        if version.size_bytes > MAX_CONFIG_BYTES:
            raise UnsupportedTextFile(name, "the file is too large to edit here")
        data, _cut = self._store.read_bytes(server_id, name, TextFileKind.CONFIG, MAX_CONFIG_BYTES)
        if b"\x00" in data:
            raise UnsupportedTextFile(name, "the file is not text")
        # The editor works with LF line ends; the file keeps its own line endings when saved.
        return ConfigText(name, _decode(data).replace(CRLF, LF), version)

    def save_config(self, server_id: str, name: str, text: str, opened: FileVersion) -> FileVersion:
        """Save ``text`` while the server is stopped and the file is unchanged since it was opened."""
        if self._active_server() == server_id:
            raise ServerIsRunning(server_id)
        if len(text.encode("utf-8")) > MAX_CONFIG_BYTES:
            raise UnsupportedTextFile(name, "the text is too large")
        if self._store.version(server_id, name) != opened:
            raise ConfigChangedOnDisk(name)
        self._store.write_config(server_id, name, text)
        return self._store.version(server_id, name)


__all__ = [
    "MAX_CONFIG_BYTES",
    "MAX_READ_BYTES",
    "ConfigChangedOnDisk",
    "ConfigText",
    "FileVersion",
    "LogText",
    "ServerTextFiles",
    "TextFile",
    "TextFileKind",
    "TextFileStore",
    "UnsupportedTextFile",
    "crash_description",
]
