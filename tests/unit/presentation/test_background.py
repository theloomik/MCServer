"""Tray, close-to-tray, the server started with MCServer, start with Windows and MCServer updates (2.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject, Signal
from pytestqt.qtbot import QtBot
from test_m2_gui import SURVIVAL, Setup

from mcserver.application.app_updates import AppRelease
from mcserver.presentation import main_window
from mcserver.presentation.app import WindowHost, start_installer
from mcserver.presentation.controllers.app_updates import AppUpdatesController, AppUpdateState
from mcserver.presentation.i18n import messages_for
from mcserver.presentation.i18n.catalog import load_catalog
from mcserver.presentation.workers import BackgroundRunner

MESSAGES = messages_for()
RELEASE = AppRelease("2.1.0", "https://github.com/x", "MCServer-2.1.0-setup.exe", "https://github.com/y", 1, "a" * 64)


class FakeTray(QObject):
    open_requested = Signal()
    stop_requested = Signal()
    exit_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []
        self.status: list[str | None] = []
        self.shown = False

    def show(self) -> None:
        self.shown = True

    def hide(self) -> None:
        self.shown = False

    def show_status(self, running: str | None) -> None:
        self.status.append(running)

    def message(self, title: str, text: str) -> None:
        self.messages.append(text)


def tray_setup(qtbot: QtBot, root: Path, **options: Any) -> tuple[Setup, FakeTray]:
    tray = FakeTray()
    setup = Setup(qtbot, root, SURVIVAL, window_options={"tray_factory": lambda _messages, _parent: tray, **options})
    return setup, tray


def test_closing_while_a_server_runs_keeps_mcserver_in_the_tray(qtbot: QtBot, tmp_path: Path) -> None:
    setup, tray = tray_setup(qtbot, tmp_path)
    assert tray.shown
    setup.select()
    setup.coordinator.start_server("survival")
    qtbot.waitUntil(lambda: setup.window.dashboard_controller.active_server_id == "survival")

    setup.window.close()
    assert not setup.window.isVisible() and setup.coordinator.active_server_id == "survival"
    assert tray.messages == [MESSAGES.text("tray.still_running", server_id="survival")]
    setup.window.close()
    assert len(tray.messages) == 1  # told once per session

    tray.open_requested.emit()
    assert setup.window.isVisible()


def test_without_a_running_server_or_with_the_setting_off_the_window_closes(qtbot: QtBot, tmp_path: Path) -> None:
    setup, tray = tray_setup(qtbot, tmp_path / "a")
    setup.window.close()
    assert not setup.window.isVisible() and tray.messages == []

    off, off_tray = tray_setup(qtbot, tmp_path / "b")
    off.settings.update(close_to_tray=False)
    off.select()
    off.coordinator.start_server("survival")
    qtbot.waitUntil(lambda: off.window.dashboard_controller.active_server_id == "survival")
    off.window.close()  # asks to stop instead (the test answers yes)
    assert off_tray.messages == []


def test_exit_from_the_tray_takes_the_normal_stop_path(qtbot: QtBot, tmp_path: Path) -> None:
    setup, tray = tray_setup(qtbot, tmp_path)
    setup.select()
    setup.coordinator.start_server("survival")
    qtbot.waitUntil(lambda: setup.window.dashboard_controller.active_server_id == "survival")
    tray.exit_requested.emit()
    assert tray.messages == []  # not hidden: exiting stops the server first
    qtbot.waitUntil(lambda: setup.coordinator.active_server_id is None)


def test_the_chosen_server_starts_with_mcserver(qtbot: QtBot, tmp_path: Path) -> None:
    setup, _tray = tray_setup(qtbot, tmp_path, startup_tasks=True)
    setup.settings.update(autostart_server="survival")
    assert setup.window.start_autostart_server()
    qtbot.waitUntil(lambda: setup.coordinator.active_server_id == "survival")

    other, _ = tray_setup(qtbot, tmp_path / "b")
    other.settings.update(autostart_server="no-such-server")
    assert not other.window.start_autostart_server()


class FakeUpdates:
    current_version = "2.0.0"

    def __init__(self, release: AppRelease | None, due: bool = True) -> None:
        self.release = release
        self.is_due = due
        self.checks = 0

    def due(self) -> bool:
        return self.is_due

    def check(self) -> AppRelease | None:
        self.checks += 1
        return self.release

    def download(self, release: AppRelease, progress: Any = None, cancel: Any = None) -> str:
        return "C:/updates/MCServer-2.1.0-setup.exe"


def test_the_daily_check_announces_a_new_version(qtbot: QtBot) -> None:
    updates = FakeUpdates(RELEASE)
    controller = AppUpdatesController(updates, BackgroundRunner())  # type: ignore[arg-type]
    found: list[object] = []
    controller.found.connect(found.append)
    assert controller.check_if_due()
    qtbot.waitUntil(lambda: bool(found))
    assert controller.state.release == RELEASE

    downloaded: list[str] = []
    controller.downloaded.connect(downloaded.append)
    controller.download()
    qtbot.waitUntil(lambda: bool(downloaded))
    assert controller.state.installer == downloaded[0]

    quiet = AppUpdatesController(FakeUpdates(RELEASE, due=False), BackgroundRunner())  # type: ignore[arg-type]
    assert not quiet.check_if_due()


def test_settings_show_the_new_options_and_the_update_state(qtbot: QtBot, tmp_path: Path) -> None:
    updates = FakeUpdates(None)
    setup, _tray = tray_setup(qtbot, tmp_path)
    setup.window.app_updates_controller._service = updates  # type: ignore[assignment]
    setup.window.open_settings_dialog()
    dialog = setup.window.settings_dialog
    assert dialog is not None
    assert not dialog.login_check.isEnabled()  # run from source: not offered
    assert dialog.autostart_combo.count() == 2
    dialog.check_now_button.click()
    qtbot.waitUntil(lambda: setup.window.app_updates_controller.state.checked)
    assert dialog.update_status.text() == MESSAGES.text("settings.updates.latest", version="2.0.0")

    dialog.show_update_state(AppUpdateState(checked=True, release=RELEASE), "2.0.0")
    assert dialog.install_button.isVisibleTo(dialog)
    dialog.autostart_combo.setCurrentIndex(1)
    dialog.tray_check.setChecked(False)
    dialog.save()
    current = setup.settings.current
    assert current.autostart_server == "survival" and not current.close_to_tray


def test_texts_exist_in_both_languages() -> None:
    english, ukrainian = load_catalog("en"), load_catalog("uk")
    keys = [key for key in english if key.startswith(("tray.", "settings.updates", "updates.app", "settings.login"))]
    assert len(keys) > 20 and [key for key in keys if key not in ukrainian] == []


# --- 2.1.2: closing really exits, and the update installer starts after that ------------------------


def test_closing_for_good_announces_the_exit_but_hiding_to_the_tray_does_not(qtbot: QtBot, tmp_path: Path) -> None:
    setup, _tray = tray_setup(qtbot, tmp_path)
    exits: list[bool] = []
    setup.window.exited.connect(lambda: exits.append(True))
    setup.select()
    setup.coordinator.start_server("survival")
    qtbot.waitUntil(lambda: setup.window.dashboard_controller.active_server_id == "survival")
    setup.window.close()
    assert exits == []  # hidden to the tray: the server keeps running

    setup.window.request_exit()  # Exit from the tray (the test answers yes to stopping)
    qtbot.waitUntil(lambda: exits == [True])


def test_the_window_host_ends_mcserver_on_exit_but_not_on_a_language_change(qtbot: QtBot, tmp_path: Path) -> None:
    setup = Setup(qtbot, tmp_path)
    exits: list[bool] = []
    host = WindowHost(setup.window._services, MESSAGES, on_exit=lambda: exits.append(True))
    qtbot.addWidget(host.window)
    host.window.show()
    new = host.switch_language("uk")
    qtbot.addWidget(new)
    assert exits == []
    new.close()
    assert exits == [True]


def test_the_update_installer_waits_until_mcserver_has_exited(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main_window, "ask", lambda *_args, **_kwargs: "install")
    setup, _tray = tray_setup(qtbot, tmp_path)
    setup.window.show()
    setup.window._on_app_update_downloaded("C:/updates/MCServer-9.9.9-setup.exe")
    assert setup.window.installer_after_exit == "C:/updates/MCServer-9.9.9-setup.exe"
    assert not setup.window.isVisible()  # closed for good; run() starts the installer after the exit


def test_keeping_mcserver_open_forgets_the_update_installer(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main_window, "ask", lambda *_args, **_kwargs: "install")
    setup, _tray = tray_setup(qtbot, tmp_path)
    setup.window.show()
    setup.window.page_host.dismiss_all = lambda: False  # type: ignore[method-assign]  # something must finish first
    setup.window._on_app_update_downloaded("C:/updates/MCServer-9.9.9-setup.exe")
    assert setup.window.isVisible() and setup.window.installer_after_exit is None


def test_a_missing_installer_is_reported_not_raised() -> None:
    assert start_installer("C:/no/such/MCServer-setup.exe") is False
