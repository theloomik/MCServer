"""Player lists: commands while running, file edits while stopped, UUIDs, and the session statistics."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import pytest

from mcserver.application.errors import ServerNotRunning
from mcserver.application.player_stats import (
    PEAK_DAYS,
    PlayerSessions,
    SessionEvent,
    SessionEventKind,
    summarize,
)
from mcserver.application.players import PlayerListsBusy, PlayerManagement, PlayerNotFound
from mcserver.application.ports import OutputStream, ServerOutputLine
from mcserver.domain.lifecycle import ServerState
from mcserver.domain.players import (
    InvalidPlayerName,
    PlayerList,
    PlayerRecord,
    clean_reason,
    offline_uuid,
    validate_player_name,
)

ONLINE_UUID = "069a79f4-44e9-4726-a5be-fca90e38aaf5"


@dataclass
class Status:
    state: ServerState = ServerState.STOPPED
    active_server_id: str | None = None


@dataclass
class Coordinator:
    current: Status = field(default_factory=Status)
    sent: list[tuple[str, str]] = field(default_factory=list)

    def status(self) -> Status:
        return self.current

    def send_command(self, server_id: str, command: str) -> None:
        self.sent.append((server_id, command))


class Store:
    def __init__(self) -> None:
        self.lists: dict[PlayerList, tuple[PlayerRecord, ...]] = {kind: () for kind in PlayerList}
        self.saves = 0

    def load(self, _server_id: str, kind: PlayerList) -> tuple[PlayerRecord, ...]:
        return self.lists[kind]

    def save(self, _server_id: str, kind: PlayerList, records: tuple[PlayerRecord, ...]) -> None:
        self.lists[kind] = records
        self.saves += 1


class Properties:
    def __init__(self, **values: str) -> None:
        self.values = {"online-mode": "true", "white-list": "false", **values}
        self.saved: list[dict[str, str]] = []

    def load(self, _server_id: str):  # type: ignore[no-untyped-def]
        return type("View", (), {"values": dict(self.values)})()

    def save(self, _server_id: str, changes: dict[str, str]) -> bool:
        self.saved.append(dict(changes))
        self.values.update(changes)
        return False


class Profiles:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def uuid_for(self, name: str) -> tuple[str, str] | None:
        self.asked.append(name)
        return (ONLINE_UUID, "Notch") if name.lower() == "notch" else None


def service(online_mode: str = "true", state: ServerState = ServerState.STOPPED, active: str | None = None):  # type: ignore[no-untyped-def]
    store, properties, coordinator, profiles = (
        Store(),
        Properties(**{"online-mode": online_mode}),
        Coordinator(Status(state, active)),
        Profiles(),
    )
    return PlayerManagement(store, properties, coordinator, profiles), store, properties, coordinator, profiles  # type: ignore[arg-type]


# --- names and UUIDs -------------------------------------------------------------------------


def test_offline_uuid_matches_what_the_server_computes() -> None:
    assert offline_uuid("Notch") == "b50ad385-829d-3141-a216-7e7d7539ba7f"


@pytest.mark.parametrize("name", ["Steve", "a_b_9", ".BedrockGuy", "x"])
def test_valid_names(name: str) -> None:
    assert validate_player_name(f" {name} ") == name


@pytest.mark.parametrize("name", ["", "has space", "x" * 17, "evil\nstop", "op;stop", "ім'я"])
def test_names_that_could_not_be_players_or_would_inject_commands_are_refused(name: str) -> None:
    with pytest.raises(InvalidPlayerName):
        validate_player_name(name)


def test_reasons_are_one_short_line() -> None:
    assert clean_reason("  griefing \n spawn\r\n") == "griefing spawn"
    assert len(clean_reason("x" * 500)) == 100


# --- running server: commands ----------------------------------------------------------------


def test_a_running_server_gets_commands_and_its_files_are_left_alone() -> None:
    players, store, properties, coordinator, profiles = service(state=ServerState.RUNNING, active="survival")

    players.add("survival", PlayerList.WHITELIST, "Steve")
    players.add("survival", PlayerList.OPERATORS, "Alex")
    players.add("survival", PlayerList.BANNED, "Griefer", "broke the\nspawn")
    players.remove("survival", PlayerList.BANNED, "Griefer")
    players.remove("survival", PlayerList.OPERATORS, "Alex")
    players.remove("survival", PlayerList.WHITELIST, "Steve")
    players.kick("survival", "Steve", "afk")
    players.set_whitelist("survival", True)

    assert [command for _server, command in coordinator.sent] == [
        "whitelist add Steve",
        "op Alex",
        "ban Griefer broke the spawn",
        "pardon Griefer",
        "deop Alex",
        "whitelist remove Steve",
        "kick Steve afk",
        "whitelist on",
    ]
    assert store.saves == 0 and properties.saved == [] and profiles.asked == []
    assert players.overview("survival").running


def test_kick_needs_a_running_server_and_changes_wait_while_starting() -> None:
    stopped, *_ = service()
    with pytest.raises(ServerNotRunning):
        stopped.kick("survival", "Steve")

    starting, *_ = service(state=ServerState.STARTING, active="survival")
    with pytest.raises(PlayerListsBusy):
        starting.add("survival", PlayerList.WHITELIST, "Steve")

    other, store, *_ = service(state=ServerState.RUNNING, active="creative")
    other.add("survival", PlayerList.WHITELIST, "Notch")  # another server runs: this one's files are edited
    assert store.saves == 1


# --- stopped server: files ---------------------------------------------------------------------


def test_a_stopped_online_server_looks_players_up_at_mojang() -> None:
    players, store, _properties, _coordinator, profiles = service()

    players.add("survival", PlayerList.WHITELIST, "notch")
    players.add("survival", PlayerList.WHITELIST, "NOTCH")  # already listed: nothing happens
    assert store.lists[PlayerList.WHITELIST] == (PlayerRecord("Notch", ONLINE_UUID),)
    assert profiles.asked == ["notch"]

    with pytest.raises(PlayerNotFound):
        players.add("survival", PlayerList.WHITELIST, "NoSuchPlayer")


def test_a_stopped_offline_server_computes_ids_and_writes_full_entries() -> None:
    players, store, _properties, _coordinator, profiles = service(online_mode="false")

    players.add("survival", PlayerList.OPERATORS, "Steve")
    players.add("survival", PlayerList.BANNED, "Griefer", "spawn")

    (op,) = store.lists[PlayerList.OPERATORS]
    assert op.uuid == offline_uuid("Steve") and op.level == 4 and op.extra["bypassesPlayerLimit"] is False
    (ban,) = store.lists[PlayerList.BANNED]
    assert ban.reason == "spawn" and ban.extra["expires"] == "forever" and ban.extra["source"] == "MCServer"
    assert profiles.asked == []

    players.remove("survival", PlayerList.OPERATORS, "steve")
    assert store.lists[PlayerList.OPERATORS] == ()


def test_the_whitelist_switch_of_a_stopped_server_goes_to_server_properties() -> None:
    players, _store, properties, *_ = service()
    players.set_whitelist("survival", True)
    assert properties.saved == [{"white-list": "true"}]
    assert players.overview("survival").whitelist_enabled


# --- statistics --------------------------------------------------------------------------------

T0 = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def event(minutes: int, kind: SessionEventKind, player: str = "") -> SessionEvent:
    return SessionEvent(at(minutes), kind, player)


def test_play_time_sessions_and_last_seen() -> None:
    events = [
        event(0, SessionEventKind.START),
        event(1, SessionEventKind.JOIN, "Steve"),
        event(5, SessionEventKind.JOIN, "Alex"),
        event(31, SessionEventKind.LEAVE, "Steve"),
        event(40, SessionEventKind.JOIN, "steve"),
        event(70, SessionEventKind.STOP),
    ]
    stats = summarize("survival", events, None, at(80), timezone.utc)
    by_name = {totals.name: totals for totals in stats.players}
    assert by_name["steve"].seconds == (30 + 30) * 60 and by_name["steve"].sessions == 2
    assert by_name["Alex"].seconds == 65 * 60 and not by_name["Alex"].online
    assert by_name["steve"].last_seen == at(70)
    assert [totals.name for totals in stats.players] == ["Alex", "steve"]


def test_a_crashed_run_ends_at_its_last_event_and_a_running_one_counts_until_now() -> None:
    crashed = [
        event(0, SessionEventKind.START),
        event(1, SessionEventKind.JOIN, "Steve"),
        event(11, SessionEventKind.JOIN, "Alex"),
        event(500, SessionEventKind.START),  # no stop line before it
    ]
    stats = summarize("survival", crashed, None, at(600), timezone.utc)
    assert {totals.name: totals.seconds for totals in stats.players} == {"Steve": 600, "Alex": 0}

    running = [event(0, SessionEventKind.START), event(10, SessionEventKind.JOIN, "Steve")]
    live = summarize("survival", running, at(25), at(25), timezone.utc)
    assert live.players[0].seconds == 15 * 60 and live.players[0].online


def test_daily_peaks_cover_the_last_two_weeks() -> None:
    events = [
        event(0, SessionEventKind.JOIN, "A"),
        event(1, SessionEventKind.JOIN, "B"),
        event(2, SessionEventKind.JOIN, "C"),
        event(3, SessionEventKind.LEAVE, "A"),
        event(4, SessionEventKind.STOP),
    ]
    stats = summarize("survival", events, None, at(60 * 24 * 2), timezone.utc)
    assert len(stats.peaks) == PEAK_DAYS
    assert stats.peaks[-1].day == date(2026, 12, 3)
    assert {peak.day: peak.players for peak in stats.peaks}[date(2026, 12, 1)] == 3


class MemoryLog:
    def __init__(self) -> None:
        self.events: list[tuple[str, SessionEvent]] = []

    def append(self, server_id: str, item: SessionEvent) -> None:
        self.events.append((server_id, item))

    def read(self, server_id: str) -> tuple[SessionEvent, ...]:
        return tuple(item for owner, item in self.events if owner == server_id)


def test_console_lines_become_session_events() -> None:
    log = MemoryLog()
    sessions = PlayerSessions(log, clock=lambda: T0)
    lines = [
        "[12:00:00] [Server thread/INFO]: Starting minecraft server version 1.21.4",
        "[12:00:05] [Server thread/INFO]: Steve joined the game",
        "[12:00:06] [Server thread/INFO]: <Steve> Steve joined the game",
        "[12:01:00] [Server thread/INFO]: Steve left the game",
        "[12:02:00] [Server thread/INFO]: Stopping server",
    ]
    for number, text in enumerate(lines):
        sessions.on_line(ServerOutputLine(number, "survival", OutputStream.STDOUT, text))
    sessions.on_line(ServerOutputLine(9, "survival", OutputStream.COMMAND, "Steve joined the game"))
    assert [(item.kind, item.player) for _owner, item in log.events] == [
        (SessionEventKind.START, ""),
        (SessionEventKind.JOIN, "Steve"),
        (SessionEventKind.LEAVE, "Steve"),
        (SessionEventKind.STOP, ""),
    ]

    class Broken(MemoryLog):
        def append(self, server_id: str, item: SessionEvent) -> None:
            raise OSError("disk full")

    PlayerSessions(Broken()).on_line(ServerOutputLine(0, "s", OutputStream.STDOUT, "Steve joined the game"))
