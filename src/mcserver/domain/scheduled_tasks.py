"""Tasks a server runs on a schedule: a daily restart with warnings, and console commands (scheduler).

Times are the PC's local time. A task runs only while MCServer is open and the server runs;
an occurrence missed by more than ``GRACE`` (the PC slept, MCServer was closed) is skipped
rather than run late.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import Enum

GRACE = timedelta(minutes=2)
"""How late an occurrence may still run (the check runs every few seconds)."""
RESTART_WARNINGS = (10, 5, 1)
"""Minutes before a restart at which players are told about it."""
INTERVAL_RANGE = (5, 1440)
MAX_COMMAND_LENGTH = 200
MAX_TASKS = 20
_TIME = re.compile(r"^(?P<hour>[01]?\d|2[0-3]):(?P<minute>[0-5]\d)$")


class InvalidTask(ValueError):
    """Raised for a task MCServer cannot run."""


class TaskKind(str, Enum):
    """What a task does."""

    RESTART = "restart"
    COMMAND = "command"


@dataclass(frozen=True, slots=True)
class ScheduledTask:
    """One task: a daily ``at`` time (``HH:MM``) or an interval of ``every_minutes``."""

    task_id: str
    kind: TaskKind
    at: str | None = None
    every_minutes: int | None = None
    command: str = ""
    warn: bool = True
    """Restarts only: tell players 10, 5 and 1 minutes before."""
    enabled: bool = True

    def __post_init__(self) -> None:
        """Reject tasks that could not run."""
        if (self.at is None) == (self.every_minutes is None):
            raise InvalidTask("A task runs either at a time of day or every few minutes.")
        if self.at is not None and not _TIME.match(self.at):
            raise InvalidTask(f"{self.at!r} is not a time of day (HH:MM).")
        if self.every_minutes is not None:
            low, high = INTERVAL_RANGE
            if isinstance(self.every_minutes, bool) or not low <= self.every_minutes <= high:
                raise InvalidTask(f"The interval must be between {low} and {high} minutes.")
        if self.kind is TaskKind.RESTART and self.at is None:
            raise InvalidTask("A restart runs at a time of day.")
        if self.kind is TaskKind.COMMAND:
            command = self.command
            if not command.strip() or "\n" in command or "\r" in command or len(command) > MAX_COMMAND_LENGTH:
                raise InvalidTask(f"A command is one line of 1–{MAX_COMMAND_LENGTH} characters.")

    @property
    def time_of_day(self) -> time | None:
        """Return ``at`` as a time, if the task runs daily."""
        if self.at is None:
            return None
        hour, minute = self.at.split(":")  # the format was checked in __post_init__
        return time(int(hour), int(minute))


def clean_command(command: str) -> str:
    """Return ``command`` as the console expects it: trimmed, without a leading ``/``."""
    return command.strip().removeprefix("/").strip()


class DueKind(str, Enum):
    """What the scheduler asks for at a moment."""

    WARN = "warn"
    RESTART = "restart"
    COMMAND = "command"


@dataclass(frozen=True, slots=True)
class DueAction:
    """One thing to do now."""

    task_id: str
    kind: DueKind
    minutes_left: int = 0
    """For ``WARN``: minutes until the restart."""
    command: str = ""


def _daily(moment: time, since: datetime, now: datetime) -> Iterable[datetime]:
    day = since.date()
    while day <= now.date():
        yield datetime.combine(day, moment, tzinfo=now.tzinfo)
        day += timedelta(days=1)


def _in_window(moment: datetime, since: datetime, now: datetime) -> bool:
    return since < moment <= now and now - moment <= GRACE


def due_actions(tasks: Iterable[ScheduledTask], since: datetime, now: datetime) -> tuple[DueAction, ...]:
    """Return what enabled ``tasks`` ask for in ``(since, now]`` (local times), in time order."""
    if now <= since:
        return ()
    since = max(since, now - GRACE - timedelta(minutes=max(RESTART_WARNINGS)))
    found: list[tuple[datetime, DueAction]] = []
    for task in tasks:
        if not task.enabled:
            continue
        moment_of_day = task.time_of_day
        if moment_of_day is not None:
            for moment in _daily(moment_of_day, since - timedelta(days=1), now + timedelta(days=1)):
                if task.kind is TaskKind.RESTART:
                    if task.warn:
                        for minutes in RESTART_WARNINGS:
                            warning = moment - timedelta(minutes=minutes)
                            if _in_window(warning, since, now):
                                found.append((warning, DueAction(task.task_id, DueKind.WARN, minutes)))
                    if _in_window(moment, since, now):
                        found.append((moment, DueAction(task.task_id, DueKind.RESTART)))
                elif _in_window(moment, since, now):
                    found.append(
                        (moment, DueAction(task.task_id, DueKind.COMMAND, command=clean_command(task.command)))
                    )
        elif task.every_minutes is not None:
            step = task.every_minutes
            midnight = datetime.combine(now.date(), time(), tzinfo=now.tzinfo)
            minutes_now = int((now - midnight).total_seconds() // 60)
            moment = midnight + timedelta(minutes=minutes_now - minutes_now % step)
            if _in_window(moment, since, now):
                found.append((moment, DueAction(task.task_id, DueKind.COMMAND, command=clean_command(task.command))))
    found.sort(key=lambda item: item[0])
    return tuple(action for _moment, action in found)


__all__ = [
    "GRACE",
    "INTERVAL_RANGE",
    "MAX_COMMAND_LENGTH",
    "MAX_TASKS",
    "RESTART_WARNINGS",
    "DueAction",
    "DueKind",
    "InvalidTask",
    "ScheduledTask",
    "TaskKind",
    "clean_command",
    "due_actions",
]
