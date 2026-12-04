"""The Schedule tab, the window running due tasks, and the new Backups controls (2.1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from pytestqt.qtbot import QtBot
from test_m2_gui import SURVIVAL
from test_m2_gui import Setup as M2Setup
from test_m3_gui import Setup as M3Setup

from mcserver.application.server_tasks import ServerTasks
from mcserver.domain.lifecycle import ServerState
from mcserver.domain.scheduled_tasks import ScheduledTask, TaskKind
from mcserver.presentation.i18n import messages_for
from mcserver.presentation.i18n.catalog import load_catalog
from mcserver.presentation.views.tasks_view import describe_task

MESSAGES = messages_for()
ZONE = timezone(timedelta(hours=2))


class MemoryStore:
    def __init__(self) -> None:
        self.items: dict[str, tuple[ScheduledTask, ...]] = {}

    def load_tasks(self, server_id: str) -> tuple[ScheduledTask, ...]:
        return self.items.get(server_id, ())

    def save_tasks(self, server_id: str, tasks: tuple[ScheduledTask, ...]) -> None:
        self.items[server_id] = tasks


class Dialogs:
    def __init__(self) -> None:
        self.task: ScheduledTask | None = ScheduledTask("", TaskKind.RESTART, at="05:00")
        self.confirm = True

    def new_task(self, _kind: TaskKind) -> ScheduledTask | None:
        return self.task

    def confirm_remove(self, _description: str) -> bool:
        return self.confirm


def schedule_setup(qtbot: QtBot, root: Path):  # type: ignore[no-untyped-def]
    store, dialogs = MemoryStore(), Dialogs()
    setup = M2Setup(qtbot, root, SURVIVAL, tasks=ServerTasks(store))
    setup.window._task_dialogs = dialogs  # type: ignore[assignment]
    setup.select(0)
    view = setup.window.tasks_view
    assert view is not None
    return setup, store, dialogs, view


def wait_idle(qtbot: QtBot, setup: M2Setup) -> None:
    controller = setup.window.tasks_controller
    qtbot.waitUntil(lambda: not controller.busy and not controller.state.loading)


def test_add_switch_and_delete_tasks(qtbot: QtBot, tmp_path: Path) -> None:
    setup, store, dialogs, view = schedule_setup(qtbot, tmp_path)
    assert "schedule" in setup.dashboard.tab_keys
    wait_idle(qtbot, setup)
    assert view.empty_label.isVisibleTo(view)

    view.add_restart_button.click()
    wait_idle(qtbot, setup)
    (task,) = store.items["survival"]
    assert view.table.item(0, 1).text() == MESSAGES.text("tasks.when.daily", time="05:00")

    view.table.selectRow(0)
    assert view.toggle_button.text() == MESSAGES.text("tasks.turn_off")
    view.toggle_button.click()
    wait_idle(qtbot, setup)
    assert not store.items["survival"][0].enabled
    assert view.table.item(0, 2).text() == MESSAGES.text("tasks.state.off")

    view.table.selectRow(0)
    dialogs.confirm = False
    view.remove_button.click()
    assert len(store.items["survival"]) == 1
    dialogs.confirm = True
    view.remove_button.click()
    wait_idle(qtbot, setup)
    assert store.items["survival"] == ()
    assert task.task_id


def test_due_tasks_warn_restart_and_send_commands(qtbot: QtBot, tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    setup, store, _dialogs, _view = schedule_setup(qtbot, tmp_path)
    store.items["survival"] = (
        ScheduledTask("r", TaskKind.RESTART, at="05:00"),
        ScheduledTask("c", TaskKind.COMMAND, at="04:50", command="save-all"),
    )
    window = setup.window
    coordinator = window._services.coordinator
    sent: list[str] = []
    restarts: list[bool] = []
    monkeypatch.setattr(
        coordinator, "status", lambda: SimpleNamespace(state=ServerState.RUNNING, active_server_id="survival")
    )
    monkeypatch.setattr(coordinator, "send_command", lambda _server_id, command: sent.append(command))
    monkeypatch.setattr(window.dashboard_controller, "restart_active", lambda: restarts.append(True) or True)
    now = [datetime(2026, 12, 2, 4, 49, 55, tzinfo=ZONE)]
    window.tasks_controller._clock = lambda: now[0]

    window.run_due_tasks()  # the first check only notes the time
    for seconds in range(15, 11 * 60, 15):
        now[0] = datetime(2026, 12, 2, 4, 49, 55, tzinfo=ZONE) + timedelta(seconds=seconds)
        window.run_due_tasks()
    qtbot.waitUntil(lambda: len(sent) == 4)
    assert sorted(sent) == sorted(  # each command is sent from the thread pool
        [
            "say " + MESSAGES.text("tasks.chat.restart_in", minutes=10),
            "save-all",
            "say " + MESSAGES.text("tasks.chat.restart_in", minutes=5),
            "say " + MESSAGES.text("tasks.chat.restart_in", minutes=1),
        ]
    )
    assert restarts == [True]


def test_nothing_runs_while_no_server_runs(qtbot: QtBot, tmp_path: Path) -> None:
    setup, store, _dialogs, _view = schedule_setup(qtbot, tmp_path)
    store.items["survival"] = (ScheduledTask("c", TaskKind.COMMAND, every_minutes=5, command="save-all"),)
    assert setup.window.tasks_controller.check(None) == ()
    setup.window.run_due_tasks()  # stopped: no error, nothing sent


def test_task_descriptions_and_texts() -> None:
    restart = ScheduledTask("r", TaskKind.RESTART, at="05:00", warn=False)
    assert describe_task(MESSAGES, restart) == (
        MESSAGES.text("tasks.what.restart"),
        MESSAGES.text("tasks.when.daily", time="05:00"),
    )
    command = ScheduledTask("c", TaskKind.COMMAND, every_minutes=30, command="save-all")
    assert describe_task(MESSAGES, command)[1] == MESSAGES.text("tasks.when.every", minutes=30)
    english, ukrainian = load_catalog("en"), load_catalog("uk")
    keys = [key for key in english if key.startswith(("tasks.", "backups.location", "backups.verif"))]
    assert len(keys) > 40 and [key for key in keys if key not in ukrainian] == []


def test_backups_can_be_checked_and_moved_to_another_folder(qtbot: QtBot, tmp_path: Path) -> None:
    setup = M3Setup(qtbot, tmp_path / "servers")
    window = setup.window
    window.server_list_view.list_widget.setCurrentRow(0)
    view = window.backups_view
    assert view is not None
    controller = window.backups_controller
    view.create_requested.emit("first")
    qtbot.waitUntil(lambda: not controller.busy and bool(controller.state.backups))

    view.table.selectRow(0)
    assert view.verify_button.isEnabled()
    view.verify_button.click()
    qtbot.waitUntil(lambda: not controller.busy)
    backup_id = controller.state.backups[0].backup_id
    assert view.message.text() == MESSAGES.text("backups.verified", backup_id=backup_id)

    chosen = tmp_path / "elsewhere"
    window._ask_backup_folder = lambda: str(chosen)  # type: ignore[method-assign]
    assert not view.location_reset_button.isVisibleTo(view)
    view.location_button.click()
    qtbot.waitUntil(lambda: controller.state.location is not None)
    assert controller.state.location == str(chosen.resolve())
    assert view.location_reset_button.isVisibleTo(view)
    view.create_requested.emit("second")
    qtbot.waitUntil(lambda: not controller.busy and len(controller.state.backups) == 2)
    assert len(list((chosen / controller.state.server_id).glob("*.zip"))) == 1  # type: ignore[operator]

    view.location_reset_button.click()
    qtbot.waitUntil(lambda: controller.state.location is None and not controller.busy)
    assert len(controller.state.backups) == 1  # the one in the other folder is no longer listed

    view.size_spin.setValue(3)
    assert setup.scheduled.schedule(controller.state.server_id).max_total_gb == 3  # type: ignore[arg-type]
