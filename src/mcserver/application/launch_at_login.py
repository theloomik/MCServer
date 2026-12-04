"""Starting MCServer when the user signs in to Windows (2.1)."""

from __future__ import annotations

from typing import Protocol

MINIMIZED_ARGUMENT = "--minimized"
"""Started at sign-in: open in the notification area instead of showing the window."""


class LaunchAtLogin(Protocol):
    """The per-user "start with Windows" entry."""

    @property
    def available(self) -> bool:
        """Return whether this copy of MCServer can be started at sign-in (the installed app)."""

    def enabled(self) -> bool:
        """Return whether MCServer starts at sign-in."""

    def set_enabled(self, enabled: bool) -> None:
        """Add or remove the entry; raise ``OSError`` if Windows refuses."""


__all__ = ["MINIMIZED_ARGUMENT", "LaunchAtLogin"]
