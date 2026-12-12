"""One MCServer per user: a second start shows the running window instead (2.1.3).

Two copies would both start servers and write the same files. The first copy listens on a
local socket named after the user; a later copy sends it one line and ends. ``show`` brings the
window up; ``quiet`` (a start with Windows while MCServer already runs) changes nothing.
"""

from __future__ import annotations

import getpass
import hashlib
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SHOW = b"show"
QUIET = b"quiet"
WAIT_MS = 1500


def instance_name(user: str | None = None) -> str:
    """Return the socket name for ``user`` (the current one by default); other users get their own."""
    who = user if user is not None else getpass.getuser()
    return "MCServer.2.Instance." + hashlib.sha256(who.lower().encode("utf-8")).hexdigest()[:16]


def _allow_other_process_to_come_forward() -> None:
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY: the running copy may raise its window


def hand_over(name: str, show: bool = True, wait_ms: int = WAIT_MS) -> bool:
    """Ask the copy already listening on ``name`` to show itself; return whether one is running."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(wait_ms):
        return False
    if show:
        _allow_other_process_to_come_forward()
    socket.write((SHOW if show else QUIET) + b"\n")
    socket.flush()
    socket.waitForBytesWritten(wait_ms)  # False on Windows once the line already went out; either way it is sent
    socket.disconnectFromServer()
    if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        socket.waitForDisconnected(wait_ms)
    return True  # a copy is running, so this one must not start


class SingleInstance(QObject):
    """Listen for later copies of MCServer and report when one asks to show the window."""

    show_requested = Signal()

    def __init__(self, name: str, parent: QObject | None = None) -> None:
        """Prepare to listen on ``name``; call :meth:`listen` to start."""
        super().__init__(parent)
        self.name = name
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._accept)

    def listen(self) -> bool:
        """Start listening; return ``False`` when the name cannot be used (MCServer then runs anyway)."""
        if self._server.listen(self.name):
            return True
        QLocalServer.removeServer(self.name)  # a socket left behind by a copy that crashed
        return self._server.listen(self.name)

    def close(self) -> None:
        """Stop listening."""
        self._server.close()

    def _accept(self) -> None:
        while self._server.hasPendingConnections():
            connection = self._server.nextPendingConnection()
            connection.readyRead.connect(lambda c=connection: self._read(c))
            connection.disconnected.connect(connection.deleteLater)
            if connection.bytesAvailable():
                self._read(connection)

    def _read(self, connection: QLocalSocket) -> None:
        while connection.canReadLine():
            if bytes(connection.readLine().data()).strip() == SHOW:
                self.show_requested.emit()


__all__ = ["QUIET", "SHOW", "SingleInstance", "hand_over", "instance_name"]
