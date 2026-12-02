"""Who played when: join and leave lines are logged per server and summed into play time (statistics).

The log is best-effort, like the rest of the activity read from console output: a plugin that
rewrites join messages hides those players. A run that ends without a ``Stopping server`` line
(a crash, a kill) closes its open sessions at the last event seen in that run.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Protocol

from mcserver.application.ports import OutputStream, ServerOutputLine
from mcserver.domain.server_activity import ActivityKind, parse_activity_line

_logger = logging.getLogger(__name__)

PEAK_DAYS = 14
"""How many days the peak-players chart covers."""


class SessionEventKind(str, Enum):
    """What a log entry records."""

    START = "start"
    JOIN = "join"
    LEAVE = "leave"
    STOP = "stop"


@dataclass(frozen=True, slots=True)
class SessionEvent:
    """One entry of a server's session log (times are UTC)."""

    at: datetime
    kind: SessionEventKind
    player: str = ""


class SessionLog(Protocol):
    """Where the session events of each server are kept."""

    def append(self, server_id: str, event: SessionEvent) -> None:
        """Add ``event`` to ``server_id``'s log."""

    def read(self, server_id: str) -> tuple[SessionEvent, ...]:
        """Return ``server_id``'s events, oldest first."""


@dataclass(frozen=True, slots=True)
class PlayerTotals:
    """One player's play time on a server."""

    name: str
    seconds: int
    sessions: int
    last_seen: datetime
    online: bool


@dataclass(frozen=True, slots=True)
class DayPeak:
    """The most players online at once on one (local) day."""

    day: date
    players: int


@dataclass(frozen=True, slots=True)
class PlayerStatistics:
    """Everything the statistics part of the Players tab shows."""

    server_id: str
    players: tuple[PlayerTotals, ...]
    """Most play time first."""
    peaks: tuple[DayPeak, ...]
    """The last ``PEAK_DAYS`` days, oldest first (days without players count 0)."""


_KINDS = {
    ActivityKind.STARTING: SessionEventKind.START,
    ActivityKind.JOINED: SessionEventKind.JOIN,
    ActivityKind.LEFT: SessionEventKind.LEAVE,
    ActivityKind.STOPPING: SessionEventKind.STOP,
}


class PlayerSessions:
    """Record join and leave lines of every server and compute statistics from them."""

    def __init__(self, log: SessionLog, clock: Callable[[], datetime] | None = None) -> None:
        """Keep events in ``log``; ``clock`` returns the current UTC time (replaceable in tests)."""
        self._log = log
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def on_line(self, line: ServerOutputLine) -> None:
        """Read one output line (an output-buffer listener); never raises."""
        if line.stream is OutputStream.COMMAND:
            return
        event = parse_activity_line(line.text)
        kind = _KINDS.get(event.kind) if event is not None else None
        if event is None or kind is None:
            return
        try:
            self._log.append(line.server_id, SessionEvent(self._clock(), kind, event.name))
        except Exception:  # statistics must never disturb the console
            _logger.warning("Could not record a session event of %r.", line.server_id, exc_info=True)

    def statistics(self, server_id: str, running: bool, local_zone: timezone | None = None) -> PlayerStatistics:
        """Return play time per player and daily peaks; ``running`` counts open sessions up to now."""
        now = self._clock()
        events = self._log.read(server_id)
        return summarize(server_id, events, now if running else None, now, local_zone)


@dataclass(slots=True)
class _Totals:
    name: str
    last_seen: datetime
    seconds: int = 0
    sessions: int = 0


def summarize(
    server_id: str,
    events: Iterable[SessionEvent],
    open_until: datetime | None,
    now: datetime,
    local_zone: timezone | None = None,
) -> PlayerStatistics:
    """Sum ``events`` into totals; sessions still open end at ``open_until`` (or the run's last event)."""
    zone = local_zone or now.astimezone().tzinfo or timezone.utc
    totals: dict[str, _Totals] = {}
    open_since: dict[str, datetime] = {}
    last_event: datetime | None = None
    first_day = now.astimezone(zone).date() - timedelta(days=PEAK_DAYS - 1)
    peaks: dict[date, int] = {first_day + timedelta(days=offset): 0 for offset in range(PEAK_DAYS)}

    def note_peak(at: datetime) -> None:
        day = at.astimezone(zone).date()
        if day in peaks:
            peaks[day] = max(peaks[day], len(open_since))

    def close(key: str, at: datetime) -> None:
        since = open_since.pop(key, None)
        if since is not None:
            entry = totals[key]
            entry.seconds += max(0, int((at - since).total_seconds()))
            entry.last_seen = max(entry.last_seen, at)

    def close_all(at: datetime) -> None:
        for key in list(open_since):
            close(key, at)

    for event in sorted(events, key=lambda item: item.at):
        if event.kind is SessionEventKind.STOP:
            close_all(event.at)
        elif event.kind is SessionEventKind.START:
            close_all(last_event or event.at)  # the previous run ended without a stop line
        elif event.kind is SessionEventKind.JOIN and event.player:
            key = event.player.lower()
            entry = totals.setdefault(key, _Totals(event.player, event.at))
            entry.name = event.player
            entry.last_seen = max(entry.last_seen, event.at)
            if key not in open_since:
                entry.sessions += 1
                open_since[key] = event.at
            note_peak(event.at)
        elif event.kind is SessionEventKind.LEAVE and event.player:
            close(event.player.lower(), event.at)
        last_event = event.at
    online = set(open_since) if open_until is not None else set()
    if open_until is not None:
        note_peak(open_until)
    close_all(open_until or last_event or now)
    players = tuple(
        sorted(
            (
                PlayerTotals(entry.name, entry.seconds, entry.sessions, entry.last_seen, key in online)
                for key, entry in totals.items()
            ),
            key=lambda item: (-item.seconds, item.name.lower()),
        )
    )
    return PlayerStatistics(server_id, players, tuple(DayPeak(day, count) for day, count in sorted(peaks.items())))


__all__ = [
    "PEAK_DAYS",
    "DayPeak",
    "PlayerSessions",
    "PlayerStatistics",
    "PlayerTotals",
    "SessionEvent",
    "SessionEventKind",
    "SessionLog",
    "summarize",
]
