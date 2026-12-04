"""Add a scheduled task: a daily restart, or a console command at a time or every few minutes."""

from __future__ import annotations

from typing import Protocol

from PySide6.QtCore import QTime
from PySide6.QtWidgets import QCheckBox, QComboBox, QLineEdit, QSpinBox, QTimeEdit, QWidget

from mcserver.domain.scheduled_tasks import (
    INTERVAL_RANGE,
    MAX_COMMAND_LENGTH,
    InvalidTask,
    ScheduledTask,
    TaskKind,
    clean_command,
)
from mcserver.presentation.dialogs.confirm_dialog import Choice, ask, run_dialog
from mcserver.presentation.dialogs.form import FormDialog, primary_button, secondary_button
from mcserver.presentation.i18n import Messages

DEFAULT_RESTART_TIME = QTime(5, 0)
DEFAULT_INTERVAL = 30


class TaskDialog(FormDialog):
    """Collect one task of ``kind``; ``task`` holds it after ``accept``."""

    def __init__(self, kind: TaskKind, messages: Messages, parent: QWidget | None = None) -> None:
        """Build the fields for ``kind``."""
        text = messages.text
        super().__init__(text(f"tasks.dialog.title.{kind.value}"), text(f"tasks.dialog.intro.{kind.value}"), parent)
        self.kind = kind
        self.task: ScheduledTask | None = None
        self.command_edit = QLineEdit()
        self.command_edit.setMaxLength(MAX_COMMAND_LENGTH)
        self.command_edit.setPlaceholderText(text("tasks.dialog.command_placeholder"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem(text("tasks.dialog.mode.daily"), "daily")
        self.mode_combo.addItem(text("tasks.dialog.mode.every"), "every")
        self.time_edit = QTimeEdit(DEFAULT_RESTART_TIME)
        self.time_edit.setDisplayFormat("HH:mm")
        self.every_spin = QSpinBox()
        self.every_spin.setRange(*INTERVAL_RANGE)
        self.every_spin.setValue(DEFAULT_INTERVAL)
        self.every_spin.setSuffix(text("tasks.dialog.minutes_suffix"))
        self.warn_check = QCheckBox(text("tasks.dialog.warn"))
        self.warn_check.setChecked(True)
        if kind is TaskKind.COMMAND:
            self.add_field(text("tasks.dialog.command"), self.command_edit, text("tasks.dialog.command_hint"))
            self.add_field(text("tasks.dialog.mode"), self.mode_combo)
            self.add_field(text("tasks.dialog.every"), self.every_spin)
            self.mode_combo.currentIndexChanged.connect(self._update)
            self.command_edit.textChanged.connect(self._update)
        self.add_field(text("tasks.dialog.time"), self.time_edit, text("tasks.dialog.time_hint"))
        if kind is TaskKind.RESTART:
            self.body.addWidget(self.warn_check)
        cancel = secondary_button(text("dialog.cancel"))
        cancel.clicked.connect(self.reject)
        self.ok_button = primary_button(text("tasks.dialog.ok"))
        self.ok_button.clicked.connect(self._submit)
        self.add_buttons(cancel, self.ok_button)
        self._update()

    @property
    def daily(self) -> bool:
        """Return whether the task runs at a time of day."""
        return self.kind is TaskKind.RESTART or self.mode_combo.currentData() == "daily"

    def _update(self) -> None:
        daily = self.daily
        self.time_edit.setEnabled(daily)
        self.every_spin.setEnabled(not daily)
        ready = self.kind is TaskKind.RESTART or bool(clean_command(self.command_edit.text()))
        self.ok_button.setEnabled(ready)

    def _submit(self) -> None:
        at = self.time_edit.time().toString("HH:mm") if self.daily else None
        try:
            self.task = ScheduledTask(
                task_id="",
                kind=self.kind,
                at=at,
                every_minutes=None if self.daily else self.every_spin.value(),
                command=clean_command(self.command_edit.text()) if self.kind is TaskKind.COMMAND else "",
                warn=self.warn_check.isChecked(),
            )
        except InvalidTask as error:
            self.show_error(str(error))
            return
        self.accept()


class TaskDialogs(Protocol):
    """Ask about tasks; tests replace it with answers."""

    def new_task(self, kind: TaskKind) -> ScheduledTask | None:
        """Return a new task of ``kind``, or ``None``."""

    def confirm_remove(self, description: str) -> bool:
        """Return whether the task described by ``description`` should be deleted."""


class QtTaskDialogs:
    """In-window pages for ``TaskDialogs``."""

    def __init__(self, parent: QWidget, messages: Messages) -> None:
        """Show pages over ``parent``."""
        self._parent = parent
        self._messages = messages

    def new_task(self, kind: TaskKind) -> ScheduledTask | None:
        """Ask for a task of ``kind``."""
        dialog = TaskDialog(kind, self._messages, self._parent)
        accepted = run_dialog(self._parent, dialog) == TaskDialog.DialogCode.Accepted
        task = dialog.task
        dialog.deleteLater()
        return task if accepted else None

    def confirm_remove(self, description: str) -> bool:
        """Ask before deleting a task."""
        text = self._messages.text
        answer = ask(
            self._parent,
            text("tasks.remove.title"),
            text("tasks.remove.text", task=description),
            [Choice("cancel", text("dialog.cancel")), Choice("yes", text("tasks.remove.ok"), "danger")],
            tone="danger",
            default="cancel",
        )
        return answer == "yes"


__all__ = ["QtTaskDialogs", "TaskDialog", "TaskDialogs"]
