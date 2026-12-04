"""Schedule tab: daily restarts and console commands of the selected server."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QTableWidgetItem, QVBoxLayout

from mcserver.domain.scheduled_tasks import ScheduledTask, TaskKind
from mcserver.presentation.controllers.tasks import TasksState
from mcserver.presentation.errors import render_message
from mcserver.presentation.i18n import Messages
from mcserver.presentation.views.widgets import Banner, button, data_table, icon_label, panel_bar

COLUMNS = ("what", "when", "state")


def describe_task(messages: Messages, task: ScheduledTask) -> tuple[str, str]:
    """Return what ``task`` does and when, as shown in the list."""
    text = messages.text
    if task.kind is TaskKind.RESTART:
        what = text("tasks.what.restart_warn" if task.warn else "tasks.what.restart")
    else:
        what = text("tasks.what.command", command=task.command)
    when = text("tasks.when.daily", time=task.at) if task.at else text("tasks.when.every", minutes=task.every_minutes)
    return what, when


class TasksView(QFrame):
    """Render ``TasksState``; emits intents and asks no questions itself."""

    add_requested = Signal(object)  # TaskKind
    remove_requested = Signal(object)  # ScheduledTask
    toggle_requested = Signal(str, bool)  # task id, enabled

    def __init__(self, messages: Messages) -> None:
        """Build the empty view."""
        super().__init__()
        self.setProperty("card", True)
        self._messages = messages
        self._state = TasksState()
        text = messages.text
        toolbar, bar = panel_bar("top")
        self.add_restart_button = button(text("tasks.add.restart"), "secondary", "restart")
        self.add_restart_button.clicked.connect(lambda: self.add_requested.emit(TaskKind.RESTART))
        self.add_command_button = button(text("tasks.add.command"), "secondary", "plus")
        self.add_command_button.clicked.connect(lambda: self.add_requested.emit(TaskKind.COMMAND))
        title = QLabel(text("tasks.title"))
        title.setObjectName("controlHint")
        title.setWordWrap(True)
        bar.addWidget(icon_label("restart"))
        bar.addWidget(title, 1)
        bar.addWidget(self.add_restart_button)
        bar.addWidget(self.add_command_button)

        self.banner = Banner()
        self.hint = QLabel(text("tasks.hint"))
        self.hint.setObjectName("fieldHint")
        self.hint.setWordWrap(True)
        notices = QVBoxLayout()
        notices.setContentsMargins(16, 12, 16, 4)
        notices.setSpacing(8)
        notices.addWidget(self.banner)
        notices.addWidget(self.hint)

        self.table = data_table(len(COLUMNS), [text(f"tasks.column.{name}") for name in COLUMNS], text("tasks.a11y"))
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.empty_label = QLabel(text("tasks.empty"))
        self.empty_label.setObjectName("emptyText")
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        footer, actions = panel_bar("bottom")
        actions.setContentsMargins(16, 10, 12, 10)
        self.toggle_button = button(text("tasks.turn_off"), "secondary", "check")
        self.toggle_button.clicked.connect(self._on_toggle)
        self.remove_button = button(text("tasks.remove"), "danger", "trash")
        self.remove_button.clicked.connect(self._on_remove)
        actions.addStretch(1)
        actions.addWidget(self.toggle_button)
        actions.addWidget(self.remove_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        layout.addWidget(toolbar)
        layout.addLayout(notices)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.empty_label, 1)
        layout.addWidget(footer)
        self.show_state(self._state)

    def selected_task(self) -> ScheduledTask | None:
        """Return the selected task, if any."""
        rows = self.table.selectionModel().selectedRows()
        index = rows[0].row() if rows else -1
        tasks = self._state.tasks
        return tasks[index] if 0 <= index < len(tasks) else None

    def show_state(self, state: TasksState) -> None:
        """Render ``state``; keeps the selection when the same task is still listed."""
        previous = self.selected_task()
        self._state = state
        text = self._messages.text
        self.table.setRowCount(len(state.tasks))
        for row, task in enumerate(state.tasks):
            what, when = describe_task(self._messages, task)
            status = text("tasks.state.on" if task.enabled else "tasks.state.off")
            for column, value in enumerate((what, when, status)):
                self.table.setItem(row, column, QTableWidgetItem(value))
            if previous is not None and task.task_id == previous.task_id:
                self.table.selectRow(row)
        self.table.setVisible(bool(state.tasks))
        self.empty_label.setVisible(not state.tasks and not state.loading)
        if state.message is None:
            self.banner.clear()
        else:
            self.banner.show_message(render_message(self._messages, state.message), state.tone)
        for widget in (self.add_restart_button, self.add_command_button):
            widget.setEnabled(state.can_change)
        self._update_buttons()

    def _update_buttons(self) -> None:
        task = self.selected_task()
        allowed = task is not None and self._state.can_change
        self.toggle_button.setEnabled(allowed)
        self.remove_button.setEnabled(allowed)
        key = "tasks.turn_on" if task is not None and not task.enabled else "tasks.turn_off"
        self.toggle_button.setText(self._messages.text(key))

    def _on_toggle(self) -> None:
        task = self.selected_task()
        if task is not None:
            self.toggle_requested.emit(task.task_id, not task.enabled)

    def _on_remove(self) -> None:
        task = self.selected_task()
        if task is not None:
            self.remove_requested.emit(task)


__all__ = ["TasksView", "describe_task"]
