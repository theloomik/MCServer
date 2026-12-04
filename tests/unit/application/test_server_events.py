"""Server events from status changes and console lines."""

from __future__ import annotations

from mcserver.application.ports import OutputStream, ServerOutputLine
from mcserver.application.server_events import (
    LAG_REPEAT_SECONDS,
    EventKind,
    ServerEvent,
    ServerEvents,
    StatusPoint,
    status_events,
)
from mcserver.domain.lifecycle import ServerState

FAILURE = object()


def point(state: ServerState, active: str | None = "survival", failure: object | None = None) -> StatusPoint:
    return StatusPoint(state, active, failure)


def kinds(previous: StatusPoint, current: StatusPoint) -> list[EventKind]:
    return [event.kind for event in status_events(previous, current)]


def test_status_changes_become_start_stop_and_crash() -> None:
    stopped = point(ServerState.STOPPED, None)
    assert kinds(point(ServerState.STARTING), point(ServerState.RUNNING)) == [EventKind.STARTED]
    assert kinds(point(ServerState.STOPPING), stopped) == [EventKind.STOPPED]
    assert kinds(point(ServerState.RUNNING), point(ServerState.STOPPED, None, FAILURE)) == [EventKind.CRASHED]
    assert kinds(point(ServerState.STARTING), point(ServerState.STOPPED, None, FAILURE)) == [EventKind.CRASHED]
    assert kinds(point(ServerState.STARTING), stopped) == []  # a cancelled start is not news
    old = point(ServerState.RUNNING, failure=FAILURE)
    assert kinds(old, point(ServerState.STOPPED, None, FAILURE)) == [EventKind.STOPPED]  # an old failure
    assert kinds(stopped, stopped) == []


def line(text: str, server_id: str = "survival") -> ServerOutputLine:
    return ServerOutputLine(0, server_id, OutputStream.STDOUT, text)


def test_console_lines_become_joins_leaves_and_spaced_out_lag() -> None:
    now = [1000.0]
    events = ServerEvents(clock=lambda: now[0])
    seen: list[ServerEvent] = []
    events.subscribe(seen.append)
    events.on_line(line("[12:00:00] [Server thread/INFO]: Steve joined the game"))
    events.on_line(line("[12:00:01] [Server thread/INFO]: Steve left the game"))
    lag = "[12:00:02] [Server thread/WARN]: Can't keep up! Is the server overloaded? Running 2034ms or 40 ticks behind"
    events.on_line(line(lag))
    events.on_line(line(lag))
    now[0] += LAG_REPEAT_SECONDS
    events.on_line(line(lag))
    events.on_line(ServerOutputLine(1, "survival", OutputStream.COMMAND, "Steve joined the game"))
    assert [(event.kind, event.player) for event in seen] == [
        (EventKind.PLAYER_JOINED, "Steve"),
        (EventKind.PLAYER_LEFT, "Steve"),
        (EventKind.LAGGING, ""),
        (EventKind.LAGGING, ""),
    ]


def test_a_failing_listener_does_not_stop_the_others() -> None:
    events = ServerEvents()
    seen: list[ServerEvent] = []

    def broken(_event: ServerEvent) -> None:
        raise RuntimeError("boom")

    events.subscribe(broken)
    unsubscribe = events.subscribe(seen.append)
    events.publish(ServerEvent(EventKind.STARTED, "survival"))
    unsubscribe()
    events.publish(ServerEvent(EventKind.STOPPED, "survival"))
    assert [event.kind for event in seen] == [EventKind.STARTED]
