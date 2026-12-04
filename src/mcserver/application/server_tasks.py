"""Scheduled tasks of each server: keep the list and say what is due (scheduler)."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime
from typing import Protocol

from mcserver.domain.scheduled_tasks import MAX_TASKS, DueAction, InvalidTask, ScheduledTask, due_actions


class TaskStore(Protocol):
    """Where each server's tasks are kept."""

    def load_tasks(self, server_id: str) -> tuple[ScheduledTask, ...]:
        """Return the stored tasks (none when there are none or the file is unreadable)."""

    def save_tasks(self, server_id: str, tasks: tuple[ScheduledTask, ...]) -> None:
        """Store ``tasks`` atomically."""


class ServerTasks:
    """Add, change and remove tasks, and find the ones due for the running server."""

    def __init__(self, store: TaskStore) -> None:
        """Keep tasks in ``store``."""
        self._store = store

    def tasks(self, server_id: str) -> tuple[ScheduledTask, ...]:
        """Return ``server_id``'s tasks in the order they were added."""
        return self._store.load_tasks(server_id)

    def add(self, server_id: str, task: ScheduledTask) -> ScheduledTask:
        """Store a new task (its identifier is assigned here) and return it."""
        tasks = self._store.load_tasks(server_id)
        if len(tasks) >= MAX_TASKS:
            raise InvalidTask(f"A server can have at most {MAX_TASKS} tasks.")
        stored = replace(task, task_id=uuid.uuid4().hex[:12])
        self._store.save_tasks(server_id, (*tasks, stored))
        return stored

    def set_enabled(self, server_id: str, task_id: str, enabled: bool) -> None:
        """Turn a task on or off."""
        tasks = self._store.load_tasks(server_id)
        self._store.save_tasks(
            server_id, tuple(replace(task, enabled=enabled) if task.task_id == task_id else task for task in tasks)
        )

    def remove(self, server_id: str, task_id: str) -> None:
        """Delete a task."""
        tasks = self._store.load_tasks(server_id)
        self._store.save_tasks(server_id, tuple(task for task in tasks if task.task_id != task_id))

    def due(self, server_id: str, since: datetime, now: datetime) -> tuple[DueAction, ...]:
        """Return what ``server_id``'s tasks ask for between ``since`` and ``now`` (local times)."""
        return due_actions(self._store.load_tasks(server_id), since, now)


__all__ = ["ServerTasks", "TaskStore"]
