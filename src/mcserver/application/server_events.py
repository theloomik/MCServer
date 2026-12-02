"""Things worth telling someone about: a server started, stopped or crashed, players came and went, lag (2.1).

Start, stop and crash come from the coordinator's status; joins, leaves and lag from console lines
(nothing is sent to the server to find them). ``ServerEvents`` hands each event to its listeners,
which may run on any thread: the GUI moves them to its own thread, Discord sends in the background.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from mcserver.application.ports import OutputStream, ServerOutputLine
from mcserver.domain.lifecycle import ServerState
from mcserver.domain.server_activity import ActivityKind, parse_activity_line

_logger = logging.getLogger(__name__)

LAG_REPEAT_SECONDS = 10 * 60
"""Lag is reported at most this often per server (the server prints the warning often)."""


class EventKind(str, Enum):
    """What happened."""

    STARTED = "started"
    STOPPED = "stopped"
    CRASHED = "crashed"
    PLAYER_JOINED = "player_joined"
    PLAYER_LEFT = "player_left"
    LAGGING = "lagging"


@dataclass(frozen=True, slots=True)
class ServerEvent:
    """One event of one server."""

    kind: EventKind
    server_id: str
    player: str = ""


@dataclass(frozen=True, slots=True)
class StatusPoint:
    """The coordinator's status at one moment, as far as events care."""

    state: ServerState
    active_server_id: str | None
    failure: object | None = None
    """The last failure object; a new one (by identity) after a run means it crashed."""


def status_events(previous: StatusPoint, current: StatusPoint) -> tuple[ServerEvent, ...]:
    """Return the start, stop or crash that happened between two status readings."""
    events: list[ServerEvent] = []
    if previous.state is not ServerState.RUNNING and current.state is ServerState.RUNNING and current.active_server_id:
        events.append(ServerEvent(EventKind.STARTED, current.active_server_id))
    was_active = previous.state in (
        ServerState.STARTING,
        ServerState.RUNNING,
        ServerState.STOPPING,
        ServerState.KILLING,
    )
    if was_active and current.state is ServerState.STOPPED and previous.active_server_id:
        failed = current.failure is not None and current.failure is not previous.failure
        kind = EventKind.CRASHED if failed else EventKind.STOPPED
        if failed or previous.state is not ServerState.STARTING:
            events.append(ServerEvent(kind, previous.active_server_id))
    return tuple(events)


Listener = Callable[[ServerEvent], None]


class ServerEvents:
    """Collect events from status changes and console lines and hand them to listeners."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Use ``clock`` to space out lag reports."""
        self._clock = clock
        self._listeners: list[Listener] = []
        self._lag_reported: dict[str, float] = {}
        self._lock = threading.Lock()

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Call ``listener`` for every event; return a function that unsubscribes it."""
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return unsubscribe

    def publish(self, event: ServerEvent) -> None:
        """Hand ``event`` to every listener; a failing listener is logged and does not stop the others."""
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                _logger.warning("A listener failed on %s.", event, exc_info=True)

    def on_line(self, line: ServerOutputLine) -> None:
        """Read one console line (an output-buffer listener)."""
        if line.stream is OutputStream.COMMAND:
            return
        parsed = parse_activity_line(line.text)
        if parsed is None:
            return
        if parsed.kind is ActivityKind.JOINED:
            self.publish(ServerEvent(EventKind.PLAYER_JOINED, line.server_id, parsed.name))
        elif parsed.kind is ActivityKind.LEFT:
            self.publish(ServerEvent(EventKind.PLAYER_LEFT, line.server_id, parsed.name))
        elif parsed.kind is ActivityKind.LAGGING:
            now = self._clock()
            with self._lock:
                last = self._lag_reported.get(line.server_id)
                if last is not None and now - last < LAG_REPEAT_SECONDS:
                    return
                self._lag_reported[line.server_id] = now
            self.publish(ServerEvent(EventKind.LAGGING, line.server_id))


__all__ = [
    "LAG_REPEAT_SECONDS",
    "EventKind",
    "ServerEvent",
    "ServerEvents",
    "StatusPoint",
    "status_events",
]
