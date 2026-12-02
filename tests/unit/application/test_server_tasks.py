"""Scheduled tasks: validation, when they are due, and the task list (scheduler)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from mcserver.application.server_tasks import ServerTasks
from mcserver.domain.scheduled_tasks import (
    MAX_TASKS,
    DueKind,
    InvalidTask,
    ScheduledTask,
    TaskKind,
    clean_command,
    due_actions,
)
from mcserver.infrastructure.server_data import ServerFolders
from mcserver.infrastructure.task_store import TASKS_FILE, FileTaskStore

ZONE = timezone(timedelta(hours=2))


def local(hour: int, minute: int, second: int = 0, day: int = 2) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=ZONE)


RESTART = ScheduledTask("r", TaskKind.RESTART, at="05:00")
SAVE = ScheduledTask("s", TaskKind.COMMAND, every_minutes=30, command="/save-all")
SAY = ScheduledTask("m", TaskKind.COMMAND, at="20:00", command="say Event starts!")


@pytest.mark.parametrize(
    "values",
    [
        {"kind": TaskKind.RESTART, "every_minutes": 30},
        {"kind": TaskKind.COMMAND, "at": "25:00", "command": "x"},
        {"kind": TaskKind.COMMAND, "at": "5:7", "command": "x"},
        {"kind": TaskKind.COMMAND, "at": "05:00", "every_minutes": 30, "command": "x"},
        {"kind": TaskKind.COMMAND, "every_minutes": 4, "command": "x"},
        {"kind": TaskKind.COMMAND, "every_minutes": 30, "command": "  "},
        {"kind": TaskKind.COMMAND, "every_minutes": 30, "command": "say a\nstop"},
        {"kind": TaskKind.COMMAND, "every_minutes": 30, "command": "x" * 201},
    ],
)
def test_tasks_that_cannot_run_are_refused(values: dict[str, Any]) -> None:
    with pytest.raises(InvalidTask):
        ScheduledTask("x", **values)


def test_commands_lose_their_slash() -> None:
    assert clean_command("  /save-all ") == "save-all"


def test_a_daily_restart_warns_then_restarts() -> None:
    seen: list[tuple[DueKind, int]] = []
    moment = local(4, 49, 30)
    while moment < local(5, 1):
        later = moment + timedelta(seconds=15)
        seen += [(action.kind, action.minutes_left) for action in due_actions([RESTART], moment, later)]
        moment = later
    assert seen == [(DueKind.WARN, 10), (DueKind.WARN, 5), (DueKind.WARN, 1), (DueKind.RESTART, 0)]


def test_quiet_restarts_disabled_tasks_and_missed_times() -> None:
    quiet = ScheduledTask("q", TaskKind.RESTART, at="05:00", warn=False)
    assert [action.kind for action in due_actions([quiet], local(4, 40), local(5, 0, 10))] == [DueKind.RESTART]
    off = ScheduledTask("o", TaskKind.RESTART, at="05:00", enabled=False)
    assert due_actions([off], local(4, 59, 50), local(5, 0, 10)) == ()
    # The PC slept from 04:00 to 09:00: nothing runs late.
    assert due_actions([RESTART, SAY], local(4, 0), local(9, 0)) == ()
    assert due_actions([RESTART], local(5, 1), local(5, 0)) == ()


def test_restart_at_midnight_warns_the_evening_before() -> None:
    midnight = ScheduledTask("n", TaskKind.RESTART, at="00:00")
    actions = due_actions([midnight], local(23, 49, 50, day=2), local(23, 50, 5, day=2))
    assert [(action.kind, action.minutes_left) for action in actions] == [(DueKind.WARN, 10)]


def test_interval_and_daily_commands() -> None:
    actions = due_actions([SAVE, SAY], local(19, 59, 50), local(20, 0, 5))
    assert [(action.task_id, action.command) for action in actions] == [("s", "save-all"), ("m", "say Event starts!")]
    assert due_actions([SAVE], local(20, 0, 5), local(20, 0, 20)) == ()
    assert [action.task_id for action in due_actions([SAVE], local(20, 29, 55), local(20, 30, 10))] == ["s"]


class MemoryStore:
    def __init__(self) -> None:
        self.items: dict[str, tuple[ScheduledTask, ...]] = {}

    def load_tasks(self, server_id: str) -> tuple[ScheduledTask, ...]:
        return self.items.get(server_id, ())

    def save_tasks(self, server_id: str, tasks: tuple[ScheduledTask, ...]) -> None:
        self.items[server_id] = tasks


def test_the_list_assigns_ids_switches_and_removes() -> None:
    tasks = ServerTasks(MemoryStore())
    added = tasks.add("survival", RESTART)
    assert added.task_id and added.task_id != "r"
    tasks.set_enabled("survival", added.task_id, False)
    assert not tasks.tasks("survival")[0].enabled
    assert tasks.due("survival", local(4, 59, 50), local(5, 0, 10)) == ()
    tasks.remove("survival", added.task_id)
    assert tasks.tasks("survival") == ()
    for _ in range(MAX_TASKS):
        tasks.add("survival", SAVE)
    with pytest.raises(InvalidTask):
        tasks.add("survival", SAVE)


class Repository:
    def get(self, _server_id: str) -> Any:
        return type("Configuration", (), {"directory": "survival"})()


def test_the_task_file_round_trips_and_survives_damage(tmp_path: Path) -> None:
    (tmp_path / "survival").mkdir()
    store = FileTaskStore(ServerFolders(tmp_path, Repository()))  # type: ignore[arg-type]
    assert store.load_tasks("survival") == ()
    store.save_tasks("survival", (RESTART, SAVE, SAY))
    assert store.load_tasks("survival") == (RESTART, SAVE, SAY)

    path = tmp_path / "survival" / ".mcserver" / TASKS_FILE
    path.write_text('{"tasks": [{"id": "x", "kind": "restart", "every_minutes": 5}, "junk"]}', encoding="utf-8")
    assert store.load_tasks("survival") == ()
    path.write_text("{broken", encoding="utf-8")
    assert store.load_tasks("survival") == ()
