"""MCServer's icon in the Windows notification area: keeps it reachable while a server runs (2.1)."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from mcserver.presentation import icons
from mcserver.presentation.i18n import Messages


class ServerTray(QObject):
    """The tray icon with Open, Stop server and Exit; double-click opens the window."""

    open_requested = Signal()
    stop_requested = Signal()
    exit_requested = Signal()

    def __init__(self, messages: Messages, parent: QObject | None = None) -> None:
        """Create the (hidden) icon and its menu."""
        super().__init__(parent)
        self._messages = messages
        self.icon = QSystemTrayIcon(icons.app_icon(), self)
        self.menu = QMenu()
        self.open_action = QAction(messages.text("tray.open"), self.menu)
        self.open_action.triggered.connect(self.open_requested)
        self.stop_action = QAction(messages.text("tray.stop"), self.menu)
        self.stop_action.triggered.connect(self.stop_requested)
        self.exit_action = QAction(messages.text("tray.exit"), self.menu)
        self.exit_action.triggered.connect(self.exit_requested)
        self.menu.addAction(self.open_action)
        self.menu.addAction(self.stop_action)
        self.menu.addSeparator()
        self.menu.addAction(self.exit_action)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._on_activated)
        self.show_status(None)

    def show_status(self, running_server: str | None) -> None:
        """Show which server runs (in the tooltip) and whether Stop is possible."""
        text = self._messages.text
        tip = text("tray.tooltip_running", server_id=running_server) if running_server else text("tray.tooltip")
        self.icon.setToolTip(tip)
        self.stop_action.setEnabled(running_server is not None)

    def show(self) -> None:
        """Show the icon."""
        self.icon.show()

    def hide(self) -> None:
        """Remove the icon."""
        self.icon.hide()

    def message(self, title: str, text: str) -> None:
        """Show a Windows notification from the tray icon."""
        if self.icon.isVisible() and QSystemTrayIcon.supportsMessages():
            self.icon.showMessage(title, text, icons.app_icon(), 6000)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger):
            self.open_requested.emit()


def tray_available() -> bool:
    """Return whether Windows shows notification-area icons here."""
    return QSystemTrayIcon.isSystemTrayAvailable()


__all__ = ["ServerTray", "tray_available"]
