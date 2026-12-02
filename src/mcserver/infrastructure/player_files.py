"""``whitelist.json``, ``ops.json`` and ``banned-players.json`` in a server folder, and the session log (players).

Entries keep every field MCServer does not edit, so a save never loses what the server or a
plugin wrote. Files are replaced atomically. The session log is ``.mcserver/sessions.jsonl``,
one JSON object per line, moved aside to ``sessions.1.jsonl`` when it grows past 1 MB.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcserver.application.player_stats import SessionEvent, SessionEventKind
from mcserver.application.ports import ServerConfigurationRepository
from mcserver.domain.players import PlayerList, PlayerRecord, dashed_uuid

_logger = logging.getLogger(__name__)

DATA_DIRECTORY = ".mcserver"
SESSION_LOG = "sessions.jsonl"
OLD_SESSION_LOG = "sessions.1.jsonl"
MAX_SESSION_LOG_BYTES = 1_000_000
MAX_LIST_BYTES = 5_000_000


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


def _write_atomic(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _record(entry: dict[str, Any]) -> PlayerRecord | None:
    name, raw_uuid = entry.get("name"), entry.get("uuid")
    if not isinstance(name, str) or not isinstance(raw_uuid, str):
        return None
    try:
        player_uuid = dashed_uuid(raw_uuid)
    except ValueError:
        return None
    level = entry.get("level")
    reason = entry.get("reason")
    extra = {key: value for key, value in entry.items() if key not in ("name", "uuid", "level", "reason")}
    return PlayerRecord(
        name,
        player_uuid,
        level=level if isinstance(level, int) and not isinstance(level, bool) else None,
        reason=reason if isinstance(reason, str) else None,
        extra=extra,
    )


def _entry(kind: PlayerList, record: PlayerRecord) -> dict[str, Any]:
    entry: dict[str, Any] = {"uuid": record.uuid, "name": record.name}
    if kind is PlayerList.OPERATORS:
        entry["level"] = record.level if record.level is not None else 4
    entry.update({key: value for key, value in record.extra.items() if key not in entry})
    if kind is PlayerList.BANNED and record.reason:
        entry["reason"] = record.reason
    return entry


class FilePlayerListStore:
    """``PlayerListStore`` over the JSON files the Minecraft server keeps in its folder."""

    def __init__(self, folders: ServerFolders) -> None:
        """Find server folders through ``folders``."""
        self._folders = folders

    def load(self, server_id: str, kind: PlayerList) -> tuple[PlayerRecord, ...]:
        """Return the entries; a missing, empty or damaged file counts as an empty list (and is logged)."""
        path = self._folders.folder(server_id) / kind.file_name
        try:
            if not path.is_file() or path.stat().st_size > MAX_LIST_BYTES:
                return ()
            data = json.loads(path.read_text(encoding="utf-8") or "[]")
        except (OSError, ValueError):
            _logger.warning("Could not read %s of %r.", kind.file_name, server_id, exc_info=True)
            return ()
        if not isinstance(data, list):
            return ()
        records = (_record(entry) for entry in data if isinstance(entry, dict))
        return tuple(record for record in records if record is not None)

    def save(self, server_id: str, kind: PlayerList, records: tuple[PlayerRecord, ...]) -> None:
        """Write the entries in the server's own format (two-space indent)."""
        path = self._folders.folder(server_id) / kind.file_name
        _write_atomic(path, json.dumps([_entry(kind, record) for record in records], indent=2) + "\n")


class FileSessionLog:
    """``SessionLog`` in ``<server>/.mcserver/sessions.jsonl``; safe to call from several threads."""

    def __init__(self, folders: ServerFolders) -> None:
        """Find server folders through ``folders``."""
        self._folders = folders
        self._lock = threading.Lock()

    def append(self, server_id: str, event: SessionEvent) -> None:
        """Add one line; move the file aside first when it is too large."""
        directory = self._folders.folder(server_id) / DATA_DIRECTORY
        line = json.dumps(
            {"at": event.at.astimezone(timezone.utc).isoformat(timespec="seconds"), "kind": event.kind.value}
            | ({"player": event.player} if event.player else {})
        )
        with self._lock:
            directory.mkdir(exist_ok=True)
            path = directory / SESSION_LOG
            if path.is_file() and path.stat().st_size > MAX_SESSION_LOG_BYTES:
                os.replace(path, directory / OLD_SESSION_LOG)
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")

    def read(self, server_id: str) -> tuple[SessionEvent, ...]:
        """Return the events of the previous and current file; unreadable lines are skipped."""
        directory = self._folders.folder(server_id) / DATA_DIRECTORY
        events: list[SessionEvent] = []
        with self._lock:
            for name in (OLD_SESSION_LOG, SESSION_LOG):
                path = directory / name
                try:
                    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
                except OSError:
                    _logger.warning("Could not read %s of %r.", name, server_id, exc_info=True)
                    continue
                events.extend(event for event in map(_event, lines) if event is not None)
        return tuple(events)


def _event(line: str) -> SessionEvent | None:
    try:
        data = json.loads(line)
        at = datetime.fromisoformat(data["at"])
        kind = SessionEventKind(data["kind"])
    except (ValueError, KeyError, TypeError):
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    player = data.get("player", "")
    return SessionEvent(at, kind, player if isinstance(player, str) else "")


__all__ = ["FilePlayerListStore", "FileSessionLog", "ServerFolders"]
