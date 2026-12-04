"""The Players tab: lists, adding and removing with the dialogs, online actions and statistics."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from pytestqt.qtbot import QtBot
from test_m2_gui import SURVIVAL, Setup

from mcserver.application.player_stats import DayPeak, PlayerStatistics, PlayerTotals
from mcserver.application.players import PlayerListsBusy, PlayerNotFound, PlayersOverview
from mcserver.domain.lifecycle import ServerState
from mcserver.domain.players import PlayerList, PlayerRecord
from mcserver.presentation.adapters.status_poller import CoordinatorSnapshot
from mcserver.presentation.i18n import messages_for
from mcserver.presentation.i18n.catalog import load_catalog
from mcserver.presentation.views.players_view import PlayersView, format_duration

MESSAGES = messages_for()


class FakePlayers:
    def __init__(self) -> None:
        self.lists: dict[PlayerList, list[PlayerRecord]] = {kind: [] for kind in PlayerList}
        self.whitelist_enabled = False
        self.calls: list[tuple[str, ...]] = []
        self.running = False
        self.starting = False

    def overview(self, server_id: str) -> PlayersOverview:
        if self.starting:
            raise PlayerListsBusy(server_id)
        return PlayersOverview(
            server_id,
            tuple(self.lists[PlayerList.WHITELIST]),
            tuple(self.lists[PlayerList.OPERATORS]),
            tuple(self.lists[PlayerList.BANNED]),
            self.whitelist_enabled,
            True,
            self.running,
        )

    def add(self, _server_id: str, kind: PlayerList, name: str, reason: str = "") -> None:
        if name == "Nobody":
            raise PlayerNotFound(name)
        self.calls.append(("add", kind.value, name, reason))
        self.lists[kind].append(PlayerRecord(name, "00000000-0000-3000-8000-000000000001", 4, reason or None))

    def remove(self, _server_id: str, kind: PlayerList, name: str) -> None:
        self.calls.append(("remove", kind.value, name))
        self.lists[kind] = [record for record in self.lists[kind] if record.name != name]

    def kick(self, _server_id: str, name: str, reason: str = "") -> None:
        self.calls.append(("kick", name, reason))

    def set_whitelist(self, _server_id: str, enabled: bool) -> None:
        self.calls.append(("whitelist", str(enabled)))
        self.whitelist_enabled = enabled


class FakeSessions:
    def statistics(self, server_id: str, running: bool) -> PlayerStatistics:
        seen = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)
        return PlayerStatistics(
            server_id,
            (PlayerTotals("Steve", 3 * 3600 + 25 * 60, 4, seen, running),),
            tuple(DayPeak(date(2026, 11, day), day % 4) for day in range(17, 31)),
        )


class Dialogs:
    def __init__(self) -> None:
        self.entry: tuple[str, str] | None = ("Steve", "")
        self.reason_answer: str | None = "afk"
        self.confirm = True

    def new_entry(self, _kind: PlayerList) -> tuple[str, str] | None:
        return self.entry

    def reason(self, _action: str, _name: str) -> str | None:
        return self.reason_answer

    def confirm_remove(self, _kind: PlayerList, _name: str) -> bool:
        return self.confirm


def players_setup(qtbot: QtBot, root: Path) -> tuple[Setup, FakePlayers, Dialogs, PlayersView]:
    fake, dialogs = FakePlayers(), Dialogs()
    setup = Setup(qtbot, root, SURVIVAL, players=fake, player_sessions=FakeSessions())
    setup.window._player_dialogs = dialogs  # type: ignore[assignment]
    setup.select(0)
    view = setup.window.players_view
    assert view is not None
    qtbot.waitUntil(lambda: setup.window.players_controller.state.overview is not None)
    return setup, fake, dialogs, view


def wait_idle(qtbot: QtBot, setup: Setup) -> None:
    controller = setup.window.players_controller
    qtbot.waitUntil(lambda: not controller.busy and not controller.state.loading)


def test_tab_is_second_and_shows_statistics(qtbot: QtBot, tmp_path: Path) -> None:
    setup, _fake, _dialogs, view = players_setup(qtbot, tmp_path)
    assert setup.dashboard.tab_keys[:2] == ("overview", "players")
    assert view.stats_table.item(0, 0).text() == "Steve"
    assert view.stats_table.item(0, 1).text() == MESSAGES.text("players.stats.time", hours=3, minutes=25)
    assert len(view.peak_chart.values) == 14 and len(view.peak_chart.bar_rects()) == 14
    assert view.online_empty.text() == MESSAGES.text("players.online.stopped")

    plain = Setup(qtbot, tmp_path / "plain", SURVIVAL)
    assert plain.window.players_view is None


def test_add_remove_and_whitelist_switch(qtbot: QtBot, tmp_path: Path) -> None:
    setup, fake, dialogs, view = players_setup(qtbot, tmp_path)

    view.add_buttons[PlayerList.WHITELIST].click()
    wait_idle(qtbot, setup)
    assert fake.calls[-1] == ("add", "whitelist", "Steve", "")
    assert view.tables[PlayerList.WHITELIST].item(0, 0).text() == "Steve"
    assert view.banner.text.text() == MESSAGES.text("players.done.add.whitelist", name="Steve")

    view.tables[PlayerList.WHITELIST].selectRow(0)
    dialogs.confirm = False
    view.remove_buttons[PlayerList.WHITELIST].click()
    assert fake.calls[-1][0] == "add"  # cancelled
    dialogs.confirm = True
    view.remove_buttons[PlayerList.WHITELIST].click()
    wait_idle(qtbot, setup)
    assert fake.calls[-1] == ("remove", "whitelist", "Steve")

    view.whitelist_check.setChecked(True)
    wait_idle(qtbot, setup)
    assert fake.calls[-1] == ("whitelist", "True") and view.whitelist_check.isChecked()

    dialogs.entry = ("Nobody", "")
    view.add_buttons[PlayerList.OPERATORS].click()
    wait_idle(qtbot, setup)
    assert view.banner.text.text() == MESSAGES.text("errors.player_not_found", name="Nobody")


def test_online_players_can_be_kicked_banned_and_opped_while_running(qtbot: QtBot, tmp_path: Path) -> None:
    setup, fake, dialogs, view = players_setup(qtbot, tmp_path)
    controller = setup.window.players_controller
    controller.set_active_server(SURVIVAL.server_id)
    controller.set_online(("Alex", "Steve"))
    wait_idle(qtbot, setup)
    assert view.online_list.count() == 2
    assert not view.kick_button.isEnabled()

    view.online_list.setCurrentRow(1)
    assert view.kick_button.isEnabled()
    view.kick_button.click()
    wait_idle(qtbot, setup)
    assert fake.calls[-1] == ("kick", "Steve", "afk")

    dialogs.reason_answer = None
    view.ban_online_button.click()
    assert fake.calls[-1][0] == "kick"  # cancelled
    dialogs.reason_answer = "griefing"
    view.online_list.setCurrentRow(1)
    view.ban_online_button.click()
    wait_idle(qtbot, setup)
    assert fake.calls[-1] == ("add", "banned", "Steve", "griefing")
    view.online_list.setCurrentRow(0)
    view.op_online_button.click()
    wait_idle(qtbot, setup)
    assert fake.calls[-1] == ("add", "operators", "Alex", "")


def test_lists_are_read_again_once_a_starting_server_runs(qtbot: QtBot, tmp_path: Path) -> None:
    setup, fake, _dialogs, view = players_setup(qtbot, tmp_path)
    window, controller = setup.window, setup.window.players_controller
    fake.starting = True  # the lists cannot be read while the server starts
    window._publish_status_events(CoordinatorSnapshot(ServerState.STOPPED, None))
    window._publish_status_events(CoordinatorSnapshot(ServerState.STARTING, SURVIVAL.server_id))
    controller.set_active_server(SURVIVAL.server_id)
    wait_idle(qtbot, setup)
    assert view.banner.isVisibleTo(view)  # "starting or stopping"
    fake.starting, fake.running = False, True
    window._publish_status_events(CoordinatorSnapshot(ServerState.RUNNING, SURVIVAL.server_id))
    qtbot.waitUntil(lambda: controller.state.overview is not None and controller.state.overview.running)
    wait_idle(qtbot, setup)
    assert not view.banner.isVisibleTo(view)


def test_durations_and_texts() -> None:
    assert format_duration(3 * 3600 + 59 * 60 + 59) == (3, 59)
    assert format_duration(-5) == (0, 0)
    english, ukrainian = load_catalog("en"), load_catalog("uk")
    keys = [key for key in english if key.startswith("players.")]
    assert len(keys) > 60
    assert [key for key in keys if key not in ukrainian] == []
