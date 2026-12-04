"""Scheduled tasks of a server in ``<server>/.mcserver/tasks.json`` (scheduler)."""

from __future__ import annotations

import json
import logging
from typing import Any

from mcserver.domain.scheduled_tasks import InvalidTask, ScheduledTask, TaskKind
from mcserver.infrastructure.server_data import ServerFolders, write_atomic

_logger = logging.getLogger(__name__)

TASKS_FILE = "tasks.json"
FORMAT_VERSION = 1


def _task(entry: dict[str, Any]) -> ScheduledTask | None:
    try:
        return ScheduledTask(
            task_id=str(entry["id"]),
            kind=TaskKind(entry["kind"]),
            at=entry.get("at"),
            every_minutes=entry.get("every_minutes"),
            command=str(entry.get("command", "")),
            warn=bool(entry.get("warn", True)),
            enabled=bool(entry.get("enabled", True)),
        )
    except (KeyError, ValueError, TypeError, InvalidTask):
        _logger.warning("Ignoring an unreadable scheduled task: %r", entry)
        return None


def _entry(task: ScheduledTask) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": task.task_id, "kind": task.kind.value, "enabled": task.enabled}
    if task.at is not None:
        entry["at"] = task.at
    if task.every_minutes is not None:
        entry["every_minutes"] = task.every_minutes
    if task.command:
        entry["command"] = task.command
    if task.kind is TaskKind.RESTART:
        entry["warn"] = task.warn
    return entry


class FileTaskStore:
    """``TaskStore`` in each server's ``.mcserver`` folder."""

    def __init__(self, folders: ServerFolders) -> None:
        """Find server folders through ``folders``."""
        self._folders = folders

    def load_tasks(self, server_id: str) -> tuple[ScheduledTask, ...]:
        """Return the stored tasks; a missing or damaged file means none (logged)."""
        path = self._folders.data_folder(server_id) / TASKS_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return ()
        except (OSError, ValueError):
            _logger.warning("Ignoring the unreadable task list %s.", path)
            return ()
        entries = data.get("tasks") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            return ()
        tasks = (_task(entry) for entry in entries if isinstance(entry, dict))
        return tuple(task for task in tasks if task is not None)

    def save_tasks(self, server_id: str, tasks: tuple[ScheduledTask, ...]) -> None:
        """Write the list atomically."""
        folder = self._folders.data_folder(server_id)
        folder.mkdir(exist_ok=True)
        payload = {"format_version": FORMAT_VERSION, "tasks": [_entry(task) for task in tasks]}
        write_atomic(folder / TASKS_FILE, json.dumps(payload, indent=2) + "\n")


__all__ = ["FileTaskStore"]
