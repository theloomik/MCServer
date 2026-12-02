"""Post to Discord webhooks over HTTPS, and keep each server's Discord settings (2.1).

Only Discord's own hosts are contacted; redirects are not followed. Queued messages are sent one
after another from a background thread, at most one per second, and at most ``MAX_QUEUED`` wait
(more are dropped and logged), so a chatty server cannot flood a channel or slow MCServer.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from mcserver.application.discord import DiscordSettings, DiscordUnavailable, InvalidWebhook
from mcserver.application.server_events import EventKind
from mcserver.infrastructure.server_data import ServerFolders, write_atomic

_logger = logging.getLogger(__name__)

USER_AGENT = "MCServer/2.0 (+https://github.com/theloomik/MCServer)"
TIMEOUT_SECONDS = 10.0
MAX_QUEUED = 30
MIN_INTERVAL_SECONDS = 1.0
MAX_TEXT = 1900
DISCORD_FILE = "discord.json"


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]  # noqa: ANN001
        """A webhook never redirects; refuse to follow anywhere else."""
        return None


class DiscordWebhookSender:
    """``WebhookSender`` with a background queue."""

    def __init__(self, timeout: float = TIMEOUT_SECONDS) -> None:
        """Wait ``timeout`` seconds for Discord."""
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirects())
        self._queue: queue.Queue[tuple[str, str]] = queue.Queue(MAX_QUEUED)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def post(self, url: str, text: str) -> None:
        """Send now."""
        DiscordSettings(url)  # only Discord webhook addresses
        payload = json.dumps(
            {"content": text[:MAX_TEXT], "username": "MCServer", "allowed_mentions": {"parse": []}}
        ).encode("utf-8")
        request = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT}, method="POST"
        )
        try:
            # The address was checked against Discord's webhook pattern (https, discord.com) above.
            with self._opener.open(request, timeout=self._timeout) as response:  # nosec B310
                response.read(1024)
        except urllib.error.HTTPError as error:
            raise DiscordUnavailable(f"Discord answered {error.code} {error.reason}") from error
        except (OSError, ValueError) as error:
            raise DiscordUnavailable(f"no connection ({error})") from error

    def post_later(self, url: str, text: str) -> None:
        """Queue a message; a full queue drops it."""
        try:
            self._queue.put_nowait((url, text))
        except queue.Full:
            _logger.warning("Too many Discord messages waiting; one was dropped.")
            return
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._drain, name="discord-webhook", daemon=True)
                self._thread.start()

    def _drain(self) -> None:
        while True:
            try:
                url, text = self._queue.get(timeout=5)
            except queue.Empty:
                return
            try:
                self.post(url, text)
            except (DiscordUnavailable, InvalidWebhook) as error:
                _logger.warning("A Discord message was not sent: %s", error)
            time.sleep(MIN_INTERVAL_SECONDS)


def _settings(data: Any) -> DiscordSettings:
    if not isinstance(data, dict):
        return DiscordSettings()
    url = data.get("webhook_url")
    events = data.get("events")
    kinds = (
        frozenset(EventKind(value) for value in events if value in EventKind._value2member_map_)
        if isinstance(events, list)
        else None
    )
    try:
        settings = DiscordSettings(url if isinstance(url, str) and url else None)
    except InvalidWebhook:
        return DiscordSettings()
    return DiscordSettings(settings.webhook_url, kinds) if kinds is not None else settings


class FileDiscordSettings:
    """``DiscordSettingsStore`` in ``<server>/.mcserver/discord.json``."""

    def __init__(self, folders: ServerFolders) -> None:
        """Find server folders through ``folders``."""
        self._folders = folders

    def load_discord(self, server_id: str) -> DiscordSettings:
        """Return the stored settings; a missing or damaged file means off."""
        path = self._folders.data_folder(server_id) / DISCORD_FILE
        try:
            return _settings(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return DiscordSettings()
        except (OSError, ValueError):
            _logger.warning("Ignoring the unreadable Discord settings %s.", path)
            return DiscordSettings()

    def save_discord(self, server_id: str, settings: DiscordSettings) -> None:
        """Write the settings atomically."""
        folder = self._folders.data_folder(server_id)
        folder.mkdir(exist_ok=True)
        payload = {
            "format_version": 1,
            "webhook_url": settings.webhook_url,
            "events": sorted(kind.value for kind in settings.events),
        }
        write_atomic(folder / DISCORD_FILE, json.dumps(payload, indent=2) + "\n")


__all__ = ["DISCORD_FILE", "DiscordWebhookSender", "FileDiscordSettings"]
