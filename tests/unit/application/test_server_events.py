"""Server events, Discord messages and their safety rules (no real requests)."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path
from typing import Any

import pytest

from mcserver.application.discord import DEFAULT_EVENTS, DiscordNotifier, DiscordSettings, InvalidWebhook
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
from mcserver.infrastructure import discord_webhook
from mcserver.infrastructure.discord_webhook import DiscordWebhookSender, FileDiscordSettings
from mcserver.infrastructure.server_data import ServerFolders

WEBHOOK = "https://discord.com/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxyz_ABC-123"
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


@pytest.mark.parametrize(
    "url",
    [
        "http://discord.com/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxyz",
        "https://evil.com/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxyz",
        "https://discord.com.evil.com/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxyz",
        "https://discord.com/api/webhooks/1/x",
        "https://discord.com/api/webhooks/123456789012345678/abc?wait=true&x=1",
    ],
)
def test_only_discord_webhooks_are_accepted(url: str) -> None:
    with pytest.raises(InvalidWebhook):
        DiscordSettings(url)


class Sender:
    def __init__(self) -> None:
        self.queued: list[tuple[str, str]] = []
        self.sent: list[tuple[str, str]] = []

    def post(self, url: str, text: str) -> None:
        self.sent.append((url, text))

    def post_later(self, url: str, text: str) -> None:
        self.queued.append((url, text))


class Store:
    def __init__(self, settings: DiscordSettings) -> None:
        self.settings = settings

    def load_discord(self, _server_id: str) -> DiscordSettings:
        return self.settings

    def save_discord(self, _server_id: str, settings: DiscordSettings) -> None:
        self.settings = settings


def test_only_chosen_events_of_a_server_with_a_webhook_are_sent() -> None:
    sender = Sender()
    store = Store(DiscordSettings())
    notifier = DiscordNotifier(store, sender, lambda event: f"{event.kind.value} {event.player}")  # type: ignore[arg-type]
    notifier.on_event(ServerEvent(EventKind.STARTED, "survival"))
    assert sender.queued == []
    store.settings = DiscordSettings(WEBHOOK)
    notifier.on_event(ServerEvent(EventKind.PLAYER_JOINED, "survival", "Steve"))
    notifier.on_event(ServerEvent(EventKind.LAGGING, "survival"))  # not chosen by default
    assert sender.queued == [(WEBHOOK, "player_joined Steve")]
    assert EventKind.LAGGING not in DEFAULT_EVENTS
    notifier.send_test(WEBHOOK, "hello")
    assert sender.sent == [(WEBHOOK, "hello")]
    with pytest.raises(InvalidWebhook):
        notifier.send_test("https://example.com/hook", "hello")


class Repository:
    def get(self, _server_id: str) -> Any:
        return type("Configuration", (), {"directory": "survival"})()


def test_settings_file_round_trip_and_damage(tmp_path: Path) -> None:
    (tmp_path / "survival").mkdir()
    store = FileDiscordSettings(ServerFolders(tmp_path, Repository()))  # type: ignore[arg-type]
    assert store.load_discord("survival") == DiscordSettings()
    chosen = DiscordSettings(WEBHOOK, frozenset({EventKind.CRASHED, EventKind.LAGGING}))
    store.save_discord("survival", chosen)
    assert store.load_discord("survival") == chosen
    path = tmp_path / "survival" / ".mcserver" / "discord.json"
    path.write_text(json.dumps({"webhook_url": "https://evil.com/x", "events": ["crashed"]}), encoding="utf-8")
    assert store.load_discord("survival") == DiscordSettings()
    path.write_text("{broken", encoding="utf-8")
    assert store.load_discord("survival") == DiscordSettings()


class FakeOpener:
    def __init__(self) -> None:
        self.requests: list[Any] = []

    def open(self, request: Any, timeout: float) -> io.BytesIO:
        self.requests.append(request)
        return io.BytesIO(b"")


def test_messages_mention_nobody_and_are_queued(monkeypatch: pytest.MonkeyPatch) -> None:
    sender = DiscordWebhookSender()
    opener = FakeOpener()
    sender._opener = opener  # type: ignore[assignment]
    sender.post(WEBHOOK, "@everyone Steve joined")
    body = json.loads(opener.requests[0].data)
    assert body["allowed_mentions"] == {"parse": []} and body["username"] == "MCServer"
    assert opener.requests[0].get_method() == "POST"
    with pytest.raises(InvalidWebhook):
        sender.post("https://example.com/api/webhooks/1/x", "hi")

    monkeypatch.setattr(discord_webhook, "MIN_INTERVAL_SECONDS", 0)
    sender.post_later(WEBHOOK, "one")
    sender.post_later(WEBHOOK, "two")
    deadline = time.monotonic() + 5
    while len(opener.requests) < 3 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert [json.loads(request.data)["content"] for request in opener.requests[1:]] == ["one", "two"]
