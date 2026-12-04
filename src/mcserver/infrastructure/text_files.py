"""Logs, crash reports and config files inside a server folder (console, logs, configs).

Only files this module lists can be read or written: names are checked against the listing
patterns and must resolve inside the server folder, so a crafted name cannot reach elsewhere.
"""

from __future__ import annotations

import gzip
import os
import shutil
from pathlib import Path, PurePosixPath

from mcserver.application.server_text_files import FileVersion, TextFile, TextFileKind, UnsupportedTextFile
from mcserver.infrastructure.server_data import ServerFolders, write_atomic

CONFIG_SUFFIXES = (".yml", ".yaml", ".toml", ".json", ".json5", ".conf", ".cfg", ".txt")
CONFIG_FOLDERS = ("config", "plugins")
"""Folders searched (two levels deep) besides the server folder itself."""
NOT_CONFIGS = frozenset(
    {
        "whitelist.json",
        "ops.json",
        "banned-players.json",
        "banned-ips.json",
        "usercache.json",
        "version_history.json",
        "eula.txt",
        "help.yml",
        "commands.yml",
        "permissions.yml",
    }
)
"""Files with their own editor, kept by the server itself, or not worth editing as text."""
MAX_LISTED = 300


def _kind_of(name: str) -> TextFileKind | None:
    path = PurePosixPath(name)
    parts = path.parts
    if len(parts) == 2 and parts[0] == "logs" and (path.suffix == ".log" or name.endswith(".log.gz")):
        return TextFileKind.LOG
    if len(parts) == 2 and parts[0] == "crash-reports" and path.suffix == ".txt":
        return TextFileKind.CRASH_REPORT
    if path.suffix.lower() in CONFIG_SUFFIXES and path.name not in NOT_CONFIGS:
        if len(parts) == 1 or (parts[0] in CONFIG_FOLDERS and len(parts) <= 3):
            return TextFileKind.CONFIG
    return None


class LocalTextFiles:
    """``TextFileStore`` over the files of each server folder."""

    def __init__(self, folders: ServerFolders) -> None:
        """Find server folders through ``folders``."""
        self._folders = folders

    def list_files(self, server_id: str, kind: TextFileKind) -> tuple[TextFile, ...]:
        """Return the files of ``kind`` (at most ``MAX_LISTED``)."""
        root = self._folders.folder(server_id)
        if kind is TextFileKind.LOG:
            candidates = list((root / "logs").glob("*.log")) + list((root / "logs").glob("*.log.gz"))
        elif kind is TextFileKind.CRASH_REPORT:
            candidates = list((root / "crash-reports").glob("*.txt"))
        else:
            candidates = [path for path in root.iterdir() if path.is_file()] if root.is_dir() else []
            for folder in CONFIG_FOLDERS:
                base = root / folder
                if base.is_dir():
                    candidates += [path for path in base.glob("*") if path.is_file()]
                    candidates += [path for path in base.glob("*/*") if path.is_file()]
        found: list[TextFile] = []
        for path in candidates:
            name = path.relative_to(root).as_posix()
            if _kind_of(name) is not kind or path.is_symlink():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            found.append(TextFile(name, kind, stat.st_size, stat.st_mtime))
            if len(found) >= MAX_LISTED:
                break
        return tuple(found)

    def read_bytes(self, server_id: str, name: str, kind: TextFileKind, limit: int) -> tuple[bytes, bool]:
        """Return up to the last ``limit`` bytes (``.gz`` logs decompressed) and whether the start was cut."""
        path = self._path(server_id, name, kind)
        try:
            if name.endswith(".gz"):
                with gzip.open(path, "rb") as handle:
                    data = handle.read(limit * 4)
                return (data[-limit:], len(data) > limit)
            size = path.stat().st_size
            with path.open("rb") as handle:
                if size > limit:
                    handle.seek(size - limit)
                return handle.read(limit), size > limit
        except (OSError, EOFError, gzip.BadGzipFile) as error:
            raise UnsupportedTextFile(name, f"the file cannot be read ({error})") from error

    def version(self, server_id: str, name: str) -> FileVersion:
        """Return the size and modification time of a config file."""
        stat = self._path(server_id, name, TextFileKind.CONFIG).stat()
        return FileVersion(stat.st_mtime_ns, stat.st_size)

    def write_config(self, server_id: str, name: str, text: str) -> None:
        """Keep the old content in ``<name>.bak`` and write ``text`` atomically."""
        path = self._path(server_id, name, TextFileKind.CONFIG)
        backup = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup)
        newline = "\r\n" if b"\r\n" in path.read_bytes()[:4096] else "\n"
        write_atomic(path, text.replace("\r\n", "\n").replace("\n", newline) if newline != "\n" else text)
        os.utime(path)  # a fresh modification time even within the same clock tick

    def _path(self, server_id: str, name: str, kind: TextFileKind) -> Path:
        if _kind_of(name) is not kind:
            raise UnsupportedTextFile(name, "this file is not one MCServer shows")
        root = self._folders.folder(server_id)
        path = (root / name).resolve()
        if root not in path.parents or not path.is_file():
            raise UnsupportedTextFile(name, "the file does not exist")
        return path


__all__ = ["CONFIG_FOLDERS", "CONFIG_SUFFIXES", "NOT_CONFIGS", "LocalTextFiles"]
