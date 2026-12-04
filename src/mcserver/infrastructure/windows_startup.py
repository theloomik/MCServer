"""The "start with Windows" entry: ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` (2.1).

Per user, so no administrator rights are needed. Only the installed (packaged) MCServer offers it:
a copy run from source would register the Python interpreter.
"""

from __future__ import annotations

import sys
from pathlib import Path

from mcserver.application.launch_at_login import MINIMIZED_ARGUMENT

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "MCServer"


class WindowsLaunchAtLogin:
    """``LaunchAtLogin`` through the current user's Run key."""

    def __init__(self, executable: Path | None = None) -> None:
        """Register ``executable`` (default: this program when it is the packaged app)."""
        packaged = getattr(sys, "frozen", False)
        self._executable = executable or (Path(sys.executable) if packaged else None)

    @property
    def available(self) -> bool:
        """Return whether there is a program to register (and this is Windows)."""
        return sys.platform == "win32" and self._executable is not None

    @property
    def command(self) -> str:
        """Return what the entry runs."""
        return f'"{self._executable}" {MINIMIZED_ARGUMENT}'

    def enabled(self) -> bool:
        """Return whether the entry exists and points to this program."""
        if not self.available:
            return False
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, _kind = winreg.QueryValueEx(key, VALUE_NAME)
        except OSError:
            return False
        return isinstance(value, str) and value == self.command

    def set_enabled(self, enabled: bool) -> None:
        """Write or remove the entry."""
        if not self.available:
            raise OSError("only the installed MCServer can start with Windows")
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, self.command)
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass


__all__ = ["RUN_KEY", "VALUE_NAME", "WindowsLaunchAtLogin"]
