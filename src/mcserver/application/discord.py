"""Tell a Discord channel what a server does, through a webhook the user creates (opt-in, per server, 2.1).

Messages go only to Discord webhook addresses, never mention anyone (``allowed_mentions`` is empty,
so a player name cannot ping ``@everyone``) and are sent in the background without slowing the
server. The webhook address is kept in the server's ``.mcserver`` folder on this PC.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from mcserver.application.server_events import EventKind, ServerEvent

_logger = logging.getLogger(__name__)

WEBHOOK = re.compile(
    r"^https://(?:(?:ptb|canary)\.)?(?:discord\.com|discordapp\.com)/api/webhooks/\d{5,30}/[A-Za-z0-9_\-]{20,100}$"
)
DEFAULT_EVENTS = frozenset({EventKind.STARTED, EventKind.STOPPED, EventKind.CRASHED, EventKind.PLAYER_JOINED})


class InvalidWebhook(ValueError):
    """The address is not a Discord webhook."""

    def __init__(
        self, message: str = "This is not a Discord webhook address (https://discord.com/api/webhooks/…)."
    ) -> None:
        """Describe the problem."""
        super().__init__(message)


class DiscordUnavailable(RuntimeError):
    """Discord could not be reached or refused the message."""

    def __init__(self, reason: str) -> None:
        """Explain what failed."""
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class DiscordSettings:
    """Where a server's events go and which ones."""

    webhook_url: str | None = None
    events: frozenset[EventKind] = field(default_factory=lambda: DEFAULT_EVENTS)

    def __post_init__(self) -> None:
        """Accept only Discord webhook addresses."""
        if self.webhook_url is not None and not WEBHOOK.match(self.webhook_url):
            raise InvalidWebhook

    @property
    def enabled(self) -> bool:
        """Return whether messages are sent at all."""
        return self.webhook_url is not None


class DiscordSettingsStore(Protocol):
    """Each server's Discord settings."""

    def load_discord(self, server_id: str) -> DiscordSettings:
        """Return the stored settings (off when there are none or they are unreadable)."""

    def save_discord(self, server_id: str, settings: DiscordSettings) -> None:
        """Store ``settings`` atomically."""


class WebhookSender(Protocol):
    """Posts messages to webhooks."""

    def post(self, url: str, text: str) -> None:
        """Send ``text`` now; raise ``DiscordUnavailable``."""

    def post_later(self, url: str, text: str) -> None:
        """Queue ``text``; failures are logged, never raised."""


Formatter = Callable[[ServerEvent], str]


def clean_webhook(text: str) -> str | None:
    """Return the trimmed address, or ``None`` for an empty one (turns Discord off)."""
    value = text.strip()
    return value or None


class DiscordNotifier:
    """Send the chosen events of each server to its webhook."""

    def __init__(self, store: DiscordSettingsStore, sender: WebhookSender, formatter: Formatter) -> None:
        """Read settings from ``store``; ``formatter`` turns an event into the message text."""
        self._store = store
        self._sender = sender
        self._formatter = formatter

    def settings(self, server_id: str) -> DiscordSettings:
        """Return ``server_id``'s settings."""
        return self._store.load_discord(server_id)

    def save(self, server_id: str, settings: DiscordSettings) -> None:
        """Store ``server_id``'s settings."""
        self._store.save_discord(server_id, settings)

    def set_formatter(self, formatter: Formatter) -> None:
        """Use ``formatter`` from now on (the language changed)."""
        self._formatter = formatter

    def on_event(self, event: ServerEvent) -> None:
        """Queue a message when the server sends this kind of event to Discord."""
        try:
            settings = self._store.load_discord(event.server_id)
        except Exception:
            _logger.debug("No Discord settings for %r.", event.server_id, exc_info=True)
            return
        if settings.webhook_url is None or event.kind not in settings.events:
            return
        self._sender.post_later(settings.webhook_url, self._formatter(event))

    def send_test(self, webhook_url: str, text: str) -> None:
        """Send a test message to ``webhook_url`` now; raise ``InvalidWebhook`` or ``DiscordUnavailable``."""
        DiscordSettings(webhook_url)  # validates
        self._sender.post(webhook_url, text)


__all__ = [
    "DEFAULT_EVENTS",
    "DiscordNotifier",
    "DiscordSettings",
    "DiscordSettingsStore",
    "DiscordUnavailable",
    "InvalidWebhook",
    "WEBHOOK",
    "WebhookSender",
    "clean_webhook",
]
