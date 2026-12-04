"""Windows notifications for server events."""

from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot
from test_background import FakeTray
from test_m2_gui import SURVIVAL, Setup

from mcserver.application.server_events import EventKind, ServerEvent, ServerEvents
from mcserver.domain.lifecycle import ServerState
from mcserver.presentation.adapters.status_poller import CoordinatorSnapshot
from mcserver.presentation.i18n import messages_for
from mcserver.presentation.i18n.catalog import load_catalog

MESSAGES = messages_for()


def alerts_setup(qtbot: QtBot, root: Path) -> tuple[Setup, FakeTray, ServerEvents]:
    events, tray = ServerEvents(), FakeTray()
    setup = Setup(
        qtbot,
        root,
        SURVIVAL,
        window_options={"tray_factory": lambda _messages, _parent: tray},
        server_events=events,
    )
    setup.select()
    return setup, tray, events


def test_events_become_windows_notifications_only_in_the_background(qtbot: QtBot, tmp_path: Path) -> None:
    setup, tray, events = alerts_setup(qtbot, tmp_path)
    setup.window.hide()
    events.publish(ServerEvent(EventKind.CRASHED, "survival"))
    events.publish(ServerEvent(EventKind.PLAYER_JOINED, "survival", "Steve"))  # off by default
    qtbot.waitUntil(lambda: bool(tray.messages))
    qtbot.wait(50)
    assert tray.messages == [MESSAGES.text("events.crashed", server_id="survival", player="")]
    setup.settings.update(notify_players=True)
    events.publish(ServerEvent(EventKind.PLAYER_JOINED, "survival", "Steve"))
    qtbot.waitUntil(lambda: len(tray.messages) == 2)
    assert "Steve" in tray.messages[-1]
    setup.settings.update(notify_server=False)
    events.publish(ServerEvent(EventKind.STOPPED, "survival"))
    qtbot.wait(50)
    assert len(tray.messages) == 2


def test_status_changes_are_published(qtbot: QtBot, tmp_path: Path) -> None:
    setup, _tray, events = alerts_setup(qtbot, tmp_path)
    seen: list[ServerEvent] = []
    events.subscribe(seen.append)
    window = setup.window
    window._publish_status_events(CoordinatorSnapshot(ServerState.STARTING, "survival"))
    window._publish_status_events(CoordinatorSnapshot(ServerState.RUNNING, "survival"))
    window._publish_status_events(CoordinatorSnapshot(ServerState.STOPPING, "survival"))
    window._publish_status_events(CoordinatorSnapshot(ServerState.STOPPED, None))
    assert [event.kind for event in seen] == [EventKind.STARTED, EventKind.STOPPED]


def test_texts_exist_in_both_languages() -> None:
    english, ukrainian = load_catalog("en"), load_catalog("uk")
    keys = [key for key in english if key.startswith(("events.", "settings.notify"))]
    assert len(keys) > 8 and [key for key in keys if key not in ukrainian] == []
    assert not [key for key in english if key.startswith("discord.")]
