"""Windows notifications for server events, and the Discord section of the Network tab."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pytestqt.qtbot import QtBot
from test_background import FakeTray
from test_m2_gui import SURVIVAL, Setup

from mcserver.application.discord import DiscordNotifier, DiscordSettings
from mcserver.application.public_access import PublicAccess
from mcserver.application.server_address import ServerAddress
from mcserver.application.server_events import EventKind, ServerEvent, ServerEvents
from mcserver.domain.lifecycle import ServerState
from mcserver.presentation.adapters.status_poller import CoordinatorSnapshot
from mcserver.presentation.i18n import messages_for
from mcserver.presentation.i18n.catalog import load_catalog

MESSAGES = messages_for()
WEBHOOK = "https://discord.com/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxyz_ABC-123"


class Sender:
    def __init__(self) -> None:
        self.queued: list[str] = []
        self.sent: list[str] = []

    def post(self, url: str, text: str) -> None:
        self.sent.append(text)

    def post_later(self, url: str, text: str) -> None:
        self.queued.append(text)


class Store:
    def __init__(self) -> None:
        self.settings = DiscordSettings()

    def load_discord(self, _server_id: str) -> DiscordSettings:
        return self.settings

    def save_discord(self, _server_id: str, settings: DiscordSettings) -> None:
        self.settings = settings


class Addresses:
    def address(self, _server_id: str) -> ServerAddress:
        return ServerAddress("192.168.1.20", 25599)


class Mapper:
    def find_router(self, _lan: str) -> None:
        return None


def alerts_setup(qtbot: QtBot, root: Path) -> tuple[Setup, FakeTray, ServerEvents, Sender, Store]:
    events, sender, store, tray = ServerEvents(), Sender(), Store(), FakeTray()
    discord = DiscordNotifier(store, sender, lambda event: event.kind.value)  # type: ignore[arg-type]
    events.subscribe(discord.on_event)
    access = PublicAccess(Addresses(), lambda: "192.168.1.20", Mapper())  # type: ignore[arg-type]
    setup = Setup(
        qtbot,
        root,
        SURVIVAL,
        window_options={"tray_factory": lambda _messages, _parent: tray},
        server_events=events,
        discord=discord,
        public_access=access,
    )
    setup.select()
    return setup, tray, events, sender, store


def test_events_become_windows_notifications_only_in_the_background(qtbot: QtBot, tmp_path: Path) -> None:
    setup, tray, events, sender, _store = alerts_setup(qtbot, tmp_path)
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
    assert sender.queued == []  # Discord is off for this server


def test_status_changes_are_published(qtbot: QtBot, tmp_path: Path) -> None:
    setup, _tray, events, _sender, _store = alerts_setup(qtbot, tmp_path)
    seen: list[ServerEvent] = []
    events.subscribe(seen.append)
    window = setup.window
    window._publish_status_events(CoordinatorSnapshot(ServerState.STARTING, "survival"))
    window._publish_status_events(CoordinatorSnapshot(ServerState.RUNNING, "survival"))
    window._publish_status_events(CoordinatorSnapshot(ServerState.STOPPING, "survival"))
    window._publish_status_events(CoordinatorSnapshot(ServerState.STOPPED, None))
    assert [event.kind for event in seen] == [EventKind.STARTED, EventKind.STOPPED]


def test_discord_settings_are_saved_tested_and_used(qtbot: QtBot, tmp_path: Path, monkeypatch: Any) -> None:
    setup, _tray, events, sender, store = alerts_setup(qtbot, tmp_path)
    view = setup.window.network_view
    assert view is not None and view.discord_edit.isVisibleTo(view)
    view.discord_edit.setText("https://example.com/not-discord")
    view.discord_save_button.click()
    assert store.settings == DiscordSettings()
    assert MESSAGES.text("errors.invalid_webhook") in setup.window.notification_texts()

    view.discord_edit.setText(WEBHOOK)
    view.discord_checks[EventKind.LAGGING].setChecked(True)
    view.discord_save_button.click()
    assert store.settings.webhook_url == WEBHOOK and EventKind.LAGGING in store.settings.events
    events.publish(ServerEvent(EventKind.LAGGING, "survival"))
    assert sender.queued == [MESSAGES.text("events.lagging", server_id="survival", player="")]  # the window's language

    view.discord_test_button.click()
    qtbot.waitUntil(lambda: bool(sender.sent))
    assert sender.sent == [MESSAGES.text("discord.test_message", server_id="survival")]

    view.discord_edit.clear()
    view.discord_save_button.click()
    assert store.settings.webhook_url is None


def test_texts_exist_in_both_languages() -> None:
    english, ukrainian = load_catalog("en"), load_catalog("uk")
    keys = [key for key in english if key.startswith(("events.", "discord.", "settings.notify"))]
    assert len(keys) > 25 and [key for key in keys if key not in ukrainian] == []
