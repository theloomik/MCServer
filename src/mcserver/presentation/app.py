"""GUI composition root: the only presentation module that knows about Bootstrap.

``app.py`` builds the backend once, creates the main window and guarantees
that backend resources are released exactly once when the event loop ends.
Java is looked up on every start (M1-BE-05), so the backend is always built in
full; a missing Java only disables starting until Java is installed or chosen.
Everything else in ``presentation`` receives already-built Application services.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import TracebackType

from PySide6.QtCore import QLocale, QProcess, QThreadPool
from PySide6.QtWidgets import QApplication

from mcserver import APP_NAME, __version__
from mcserver.application.app_updates import AppUpdates
from mcserver.application.launch_at_login import MINIMIZED_ARGUMENT
from mcserver.application.ports import JavaRuntimeProvider
from mcserver.bootstrap.server_runtime import build_server_runtime
from mcserver.infrastructure.github_releases import GitHubReleases
from mcserver.infrastructure.psutil_metrics import total_memory_mb
from mcserver.infrastructure.windows_startup import WindowsLaunchAtLogin
from mcserver.presentation import icons
from mcserver.presentation.adapters.session_end import CRASH_STOP_TIMEOUT_SECONDS, CrashHandler, SessionEndHandler
from mcserver.presentation.adapters.single_instance import SingleInstance, hand_over, instance_name
from mcserver.presentation.appearance import apply_appearance
from mcserver.presentation.i18n import Messages, messages_for, resolve_language
from mcserver.presentation.log_file import logs_folder, start_log_file
from mcserver.presentation.main_window import MainWindow
from mcserver.presentation.paths import servers_root
from mcserver.presentation.services import PresentationServices

_JAVA_MISSING = "No usable Java runtime was found."


def build_services(root: Path, java_resolver: JavaRuntimeProvider | None = None) -> PresentationServices:
    """Build the backend for ``root``.

    The runtime launches servers from the configuration store (ADR 0009);
    MCServer 0.9.1 servers are offered for import at startup. ``java_problem`` describes a missing Java at startup; the
    GUI can detect Java again later without a restart.
    """
    runtime = build_server_runtime(root, java_resolver)
    releases = GitHubReleases(root.parent / "updates")
    releases.remove_old_installers()  # the update they brought is installed (or was not wanted) by now

    def close() -> object:
        # After an unhandled exception the graceful stop was already attempted (30 s).
        return runtime.close(0.0 if services.crashed else None)

    services = PresentationServices(
        servers_root=root,
        management=runtime.management,
        server_creation=runtime.server_creation,
        coordinator=runtime.coordinator,
        output=runtime.output,
        java_problem=None if runtime.java.status().available else _JAVA_MISSING,
        closer=close,
        provisioning=runtime.provisioning,
        java=runtime.java,
        health=runtime.health,
        settings=runtime.settings,
        adoption=runtime.adoption,
        properties=runtime.properties,
        metrics=runtime.metrics,
        backups=runtime.backups,
        activity=runtime.activity,
        auto_restart=runtime.auto_restart,
        address=runtime.address,
        scheduled_backups=runtime.scheduled_backups,
        worlds=runtime.worlds,
        jar_catalog=runtime.jar_catalog,
        system_memory_mb=total_memory_mb(),
        public_access=runtime.public_access,
        players=runtime.players,
        player_sessions=runtime.player_sessions,
        tasks=runtime.tasks,
        text_files=runtime.text_files,
        jar_updates=runtime.jar_updates,
        app_updates=AppUpdates(releases, __version__, runtime.settings),
        launch_at_login=WindowsLaunchAtLogin(),
        server_events=runtime.server_events,
    )
    # A restore cut off by a crash is repaired before anything else touches the server folders.
    runtime.backups.recover_interrupted_restores()
    return services


class WindowHost:
    """Own the main window; on a language or theme change, replace it with one built anew.

    Services (and running servers) are untouched: the new window reads the same
    coordinator, output buffer and stores, so the console history, status and
    selection come back; the old window only releases its timers and subscriptions.
    """

    _on_exit: Callable[[], None] | None = None

    def __init__(
        self, services: PresentationServices, messages: Messages, on_exit: Callable[[], None] | None = None
    ) -> None:
        """Create the first window; ``on_exit`` runs when the user closes MCServer for good."""
        self._services = services
        self._on_exit = on_exit
        self.window = self._create(messages, startup_tasks=True)

    def _create(self, messages: Messages, startup_tasks: bool = False) -> MainWindow:
        window = MainWindow(self._services, messages, first_run_guide=True, startup_tasks=startup_tasks)
        window.language_change_requested.connect(self.switch_language)
        if self._on_exit is not None:
            window.exited.connect(self._on_exit)
        return window

    def switch_language(self, language: str) -> MainWindow:
        """Show the window again in ``language`` with the same geometry, server and tab; return the new window."""
        old = self.window
        state = old.view_state()
        maximized = old.isMaximized()
        geometry = old.geometry()
        new = self._create(messages_for(language))
        new.setGeometry(geometry)
        new.restore_view_state(state)
        if maximized:
            new.showMaximized()
        elif old.isVisible():
            new.show()
        self.window = new
        old.release()
        old.hide()
        old.deleteLater()
        return new


def run(
    app: QApplication,
    services: PresentationServices,
    messages: Messages,
    minimized: bool = False,
    instance: SingleInstance | None = None,
) -> int:
    """Show the main window, run the event loop, then release backend resources once."""
    crash_handler = CrashHandler(services.coordinator, app.exit, CRASH_STOP_TIMEOUT_SECONDS)
    previous_hook = sys.excepthook

    def on_unhandled(exc_type: type[BaseException], exc: BaseException, traceback: TracebackType | None) -> None:
        services.crashed = True
        crash_handler(exc_type, exc, traceback)

    sys.excepthook = on_unhandled
    installer: str | None = None
    try:
        # The first window is built in the chosen theme (dark, light, or the Windows app mode).
        apply_appearance(services.settings.current.theme if services.settings is not None else None)
        # With a tray icon, closing the last window does not end Qt's loop, so an exit ends it here.
        # (2.1.0 waited for the window to be destroyed, which a close never did: MCServer kept running
        # hidden, and the update installer found it still running.)
        host = WindowHost(services, messages, on_exit=app.quit)
        if services.coordinator is not None:
            session_end = SessionEndHandler(
                services.coordinator, messages.text("session.block_reason"), lambda: int(host.window.winId())
            )
            app.commitDataRequest.connect(session_end)
        if minimized and host.window.tray is not None:
            app.setQuitOnLastWindowClosed(False)  # started with Windows: only the tray icon shows
        else:
            host.window.show()
        if host.window.tray is not None:
            app.setQuitOnLastWindowClosed(False)
        if instance is not None:  # a second start of MCServer shows this window instead
            instance.show_requested.connect(lambda: host.window.show_from_tray())
        code = app.exec()
        installer = host.window.installer_after_exit
        return code
    finally:
        sys.excepthook = previous_hook
        # Background tasks may still use services; let them finish before closing.
        QThreadPool.globalInstance().waitForDone()
        services.close()
        if instance is not None:
            instance.close()
        if installer is not None:
            start_installer(installer)


APP_USER_MODEL_ID = "MCServer.MCServer.2"
"""Lets Windows show MCServer's own icon on the taskbar, not Python's, and group its windows together."""


def _use_own_taskbar_entry() -> None:
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):  # an old or unusual Windows keeps the default entry; nothing else depends on it
        pass


_logger = logging.getLogger(__name__)

RUNNING_MUTEX = "MCServer.2.Running"
"""Held while MCServer runs; the installer (``AppMutex``) asks the user to close MCServer before replacing it."""
_held_mutexes: list[int] = []


def _announce_running() -> None:
    if sys.platform != "win32":
        return
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    for name in (RUNNING_MUTEX, "Global\\" + RUNNING_MUTEX):  # the Global name is seen from other user sessions too
        handle = kernel32.CreateMutexW(None, False, name)
        if handle:
            _held_mutexes.append(handle)  # released by Windows when the process ends


def _release_running_mutex() -> None:
    if sys.platform != "win32":
        return
    import ctypes

    while _held_mutexes:
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(_held_mutexes.pop()))


def start_installer(installer: str) -> bool:
    """Start a downloaded MCServer installer as MCServer's last act, so it does not find MCServer running."""
    _release_running_mutex()
    started, _pid = QProcess.startDetached(installer, [])
    if not started:
        _logger.error("Could not start the MCServer installer %s.", installer)
    return started


def main(argv: Sequence[str] | None = None) -> int:
    """Start the MCServer 2.0 GUI."""
    existing = QApplication.instance()
    app = existing if isinstance(existing, QApplication) else QApplication(list(sys.argv if argv is None else argv))
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(icons.app_icon())  # every window, including one rebuilt after a language change
    _use_own_taskbar_entry()
    arguments = list(sys.argv if argv is None else argv)
    minimized = MINIMIZED_ARGUMENT in arguments
    name = instance_name()
    if hand_over(name, show=not minimized):
        return 0  # MCServer already runs for this user and now shows its window
    instance = SingleInstance(name)
    instance.listen()
    _announce_running()
    root = servers_root()
    start_log_file(logs_folder(root), __version__)
    services = build_services(root)
    setting = services.settings.current.language if services.settings is not None else None
    language = messages_for(resolve_language(setting, QLocale.system().name()))
    return run(app, services, language, minimized, instance)
