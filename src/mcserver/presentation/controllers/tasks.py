"""Schedule tab: the task list of the selected server, and what is due for the running one."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from PySide6.QtCore import QObject, Signal

from mcserver.application.server_tasks import ServerTasks
from mcserver.domain.scheduled_tasks import DueAction, ScheduledTask
from mcserver.presentation.errors import UserMessage, describe_error
from mcserver.presentation.workers import BackgroundRunner

LocalClock = Callable[[], datetime]


def local_now() -> datetime:
    """Return the current local time, with its time zone."""
    return datetime.now().astimezone()


@dataclass(frozen=True, slots=True)
class TasksState:
    """What the schedule view shows."""

    server_id: str | None = None
    tasks: tuple[ScheduledTask, ...] = ()
    loading: bool = False
    busy: bool = False
    message: UserMessage | None = None
    tone: str = "success"

    @property
    def can_change(self) -> bool:
        """Return whether tasks can be added, switched or deleted now."""
        return self.server_id is not None and not self.busy and not self.loading


class TasksController(QObject):
    """Keep the task list current and report due actions on each ``check``."""

    state_changed = Signal(object)  # TasksState

    def __init__(
        self,
        service: ServerTasks | None,
        background: BackgroundRunner,
        parent: QObject | None = None,
        clock: LocalClock = local_now,
    ) -> None:
        """Use ``service`` (``None`` hides the schedule tab); ``clock`` returns the local time."""
        super().__init__(parent)
        self._service = service
        self._background = background
        self._clock = clock
        self._state = TasksState()
        self._checked_at: dict[str, datetime] = {}

    @property
    def available(self) -> bool:
        """Return whether the schedule tab is shown."""
        return self._service is not None

    @property
    def state(self) -> TasksState:
        """Return the current state."""
        return self._state

    @property
    def busy(self) -> bool:
        """Return whether a change is being saved."""
        return self._state.busy

    def show_server(self, server_id: str | None) -> None:
        """Show ``server_id``'s tasks."""
        if server_id == self._state.server_id:
            return
        self._publish(TasksState(server_id=server_id))
        self.refresh()

    def refresh(self) -> None:
        """Read the tasks again."""
        service, server_id = self._service, self._state.server_id
        if service is None or server_id is None:
            return
        self._publish(replace(self._state, loading=True))
        self._background.run(
            lambda: service.tasks(server_id),
            lambda tasks: self._loaded(server_id, tasks),
            lambda error: self._failed(server_id, error),
        )

    def add(self, task: ScheduledTask) -> None:
        """Store a new task."""
        self._change(lambda service, server_id: service.add(server_id, task), UserMessage("tasks.done.added"))

    def set_enabled(self, task_id: str, enabled: bool) -> None:
        """Turn a task on or off."""
        key = "tasks.done.enabled" if enabled else "tasks.done.disabled"
        self._change(lambda service, server_id: service.set_enabled(server_id, task_id, enabled), UserMessage(key))

    def remove(self, task_id: str) -> None:
        """Delete a task."""
        self._change(lambda service, server_id: service.remove(server_id, task_id), UserMessage("tasks.done.removed"))

    def check(self, running_server_id: str | None) -> tuple[DueAction, ...]:
        """Return what the running server's tasks ask for since the last check (on the GUI thread)."""
        service = self._service
        now = self._clock()
        if service is None or running_server_id is None:
            self._checked_at.clear()
            return ()
        since = self._checked_at.get(running_server_id, now)
        self._checked_at = {running_server_id: now}
        try:
            return service.due(running_server_id, since, now)
        except Exception:  # a damaged task file must not stop the window's timer
            return ()

    def _change(self, action: Callable[[ServerTasks, str], object], success: UserMessage) -> None:
        service, server_id = self._service, self._state.server_id
        if service is None or server_id is None or not self._state.can_change:
            return
        self._publish(replace(self._state, busy=True, message=None))

        def done(_result: object) -> None:
            self._publish(replace(self._state, busy=False, message=success, tone="success"))
            self.refresh()

        def failed(error: BaseException) -> None:
            self._publish(replace(self._state, busy=False, message=describe_error(error), tone="error"))
            self.refresh()

        self._background.run(lambda: action(service, server_id), done, failed)

    def _loaded(self, server_id: str, tasks: tuple[ScheduledTask, ...]) -> None:
        if server_id == self._state.server_id:
            self._publish(replace(self._state, tasks=tasks, loading=False))

    def _failed(self, server_id: str, error: BaseException) -> None:
        if server_id == self._state.server_id:
            self._publish(replace(self._state, loading=False, message=describe_error(error), tone="error"))

    def _publish(self, state: TasksState) -> None:
        self._state = state
        self.state_changed.emit(state)


__all__ = ["TasksController", "TasksState", "local_now"]
