"""Application settings as a page: appearance, Java, servers and help (UX overhaul)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from mcserver.application.errors import InvalidJavaExecutable
from mcserver.application.java_setup import JavaSetup
from mcserver.application.launch_at_login import LaunchAtLogin
from mcserver.application.settings import (
    STARTUP_TIMEOUT_RANGE,
    STOP_TIMEOUT_RANGE,
    SUPPORTED_THEMES,
    ApplicationSettings,
)
from mcserver.presentation import icons, theme
from mcserver.presentation.controllers.app_updates import AppUpdateState
from mcserver.presentation.controllers.server_management import ManagementController
from mcserver.presentation.dialogs.edit_server_dialog import JavaPicker, pick_java_with_system_dialog
from mcserver.presentation.dialogs.form import FormDialog, primary_button, secondary_button
from mcserver.presentation.errors import describe_error, render_message
from mcserver.presentation.i18n import Messages, available_languages
from mcserver.presentation.log_file import logs_folder
from mcserver.presentation.views.widgets import breakable, button, repolish

FolderOpener = Callable[[Path], bool]
CONTROL_WIDTH = 240


def _text(object_name: str, text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName(object_name)
    label.setWordWrap(True)
    return label


class SettingsDialog(FormDialog):
    """Show and change application settings; the Java choice is checked before it is saved."""

    setup_guide_requested = Signal()
    about_requested = Signal()
    check_updates_requested = Signal()
    install_update_requested = Signal()

    def __init__(
        self,
        controller: ManagementController,
        settings: ApplicationSettings,
        java: JavaSetup | None,
        messages: Messages,
        parent: QWidget | None = None,
        *,
        open_folder: FolderOpener | None = None,
        pick_java: JavaPicker | None = None,
        server_choices: Sequence[tuple[str, str]] = (),
        launch_at_login: LaunchAtLogin | None = None,
        updates_available: bool = False,
    ) -> None:
        """Build the page from the current ``settings``."""
        super().__init__(messages.text("settings.title"), messages.text("settings.subtitle"), parent)
        self.setObjectName("settingsPage")
        self._controller = controller
        self._java = java
        self._messages = messages
        self._open_folder = open_folder
        self._pick_java = pick_java or pick_java_with_system_dialog(messages)
        self._java_executable = settings.java_executable
        self._launch_at_login = launch_at_login
        text = messages.text

        # Appearance
        self.theme_combo = QComboBox()
        self.theme_combo.addItem(text("settings.theme.auto"), None)
        for name in SUPPORTED_THEMES:
            self.theme_combo.addItem(text(f"settings.theme.{name}"), name)
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(settings.theme)))
        self.language_combo = QComboBox()
        self.language_combo.addItem(text("settings.language.auto"), None)
        for code in available_languages():
            self.language_combo.addItem(text(f"settings.language.{code}"), code)
        self.language_combo.setCurrentIndex(max(0, self.language_combo.findData(settings.language)))
        appearance = self._section("settings.section.appearance", "sliders")
        self._row(appearance, "settings.theme.label", "settings.theme.hint", self.theme_combo)
        self._row(appearance, "settings.language.label", "settings.language.hint", self.language_combo)

        # Java
        java_section = self._section("settings.section.java", "java")
        self.java_status = _text("settingStatus")
        self.java_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.java_status_icon = QLabel()
        self.java_status_icon.setFixedSize(16, 16)
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        status_row.addWidget(self.java_status_icon, 0, Qt.AlignmentFlag.AlignTop)
        status_row.addWidget(self.java_status, 1)
        self.java_label = _text("fieldHint")
        self.java_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.java_check = button(text("settings.java.check"), "secondary", "restart")
        self.java_check.clicked.connect(self.refresh_java)
        self.java_choose = button(text("settings.java.choose"), "secondary", "java")
        self.java_choose.clicked.connect(self.choose_java)
        self.java_auto = button(text("settings.java.auto"), "ghost")
        self.java_auto.clicked.connect(self.use_automatic_java)
        java_buttons = QHBoxLayout()
        java_buttons.setSpacing(8)
        for widget in (self.java_check, self.java_choose, self.java_auto):
            java_buttons.addWidget(widget)
        java_buttons.addStretch(1)
        java_box = QVBoxLayout()
        java_box.setContentsMargins(16, 14, 16, 14)
        java_box.setSpacing(8)
        java_box.addLayout(status_row)
        java_box.addWidget(self.java_label)
        java_box.addLayout(java_buttons)
        java_section.addLayout(java_box)
        for widget in (self.java_check, self.java_choose, self.java_auto):
            widget.setEnabled(java is not None)

        # Servers
        servers = self._section("settings.section.servers", "server")
        # Paths get break points, so a long one wraps instead of widening the page and clipping the hints.
        self.folder_label = _text("monoValue", breakable(str(controller.servers_root)))
        self.folder_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.open_folder_button = button(text("settings.open_folder"), "secondary", "folder")
        self.open_folder_button.clicked.connect(self._open)
        folder_box = QWidget()
        folder_layout = QHBoxLayout(folder_box)
        folder_layout.setContentsMargins(0, 0, 0, 0)
        folder_layout.addWidget(self.open_folder_button)
        self._row(servers, "settings.servers_folder", None, folder_box, value=self.folder_label)
        self.stop_spin = self._seconds(STOP_TIMEOUT_RANGE, settings.stop_timeout_seconds)
        self._row(servers, "settings.stop_timeout.label", "settings.stop_timeout.hint", self.stop_spin)
        self.startup_spin = self._seconds(STARTUP_TIMEOUT_RANGE, settings.startup_timeout_seconds)
        self._row(servers, "settings.startup_timeout.label", "settings.startup_timeout.hint", self.startup_spin)
        self.auto_restart_check = QCheckBox()
        self.auto_restart_check.setChecked(settings.auto_restart)
        self._row(servers, "settings.auto_restart.label", "settings.auto_restart.hint", self.auto_restart_check)

        # Background
        background = self._section("settings.section.background", "clock")
        self.tray_check = QCheckBox()
        self.tray_check.setChecked(settings.close_to_tray)
        self._row(background, "settings.tray.label", "settings.tray.hint", self.tray_check)
        self.login_check = QCheckBox()
        login_ready = launch_at_login is not None and launch_at_login.available
        self.login_check.setEnabled(login_ready)
        self.login_check.setChecked(bool(login_ready and launch_at_login is not None and launch_at_login.enabled()))
        self._login_was = self.login_check.isChecked()
        self._row(
            background,
            "settings.login.label",
            "settings.login.hint" if login_ready else "settings.login.unavailable",
            self.login_check,
        )
        self.autostart_combo = QComboBox()
        self.autostart_combo.addItem(text("settings.autostart.none"), None)
        for server_id, name in server_choices:
            self.autostart_combo.addItem(name, server_id)
        self.autostart_combo.setCurrentIndex(max(0, self.autostart_combo.findData(settings.autostart_server)))
        self._row(background, "settings.autostart.label", "settings.autostart.hint", self.autostart_combo)

        # Notifications
        notifications = self._section("settings.section.notifications", "info")
        self.notify_server_check = QCheckBox()
        self.notify_server_check.setChecked(settings.notify_server)
        self._row(
            notifications, "settings.notify.server.label", "settings.notify.server.hint", self.notify_server_check
        )
        self.notify_players_check = QCheckBox()
        self.notify_players_check.setChecked(settings.notify_players)
        self._row(notifications, "settings.notify.players.label", None, self.notify_players_check)
        self.notify_lag_check = QCheckBox()
        self.notify_lag_check.setChecked(settings.notify_lag)
        self._row(notifications, "settings.notify.lag.label", "settings.notify.lag.hint", self.notify_lag_check)

        # Updates
        updates = self._section("settings.section.updates", "download")
        self.update_check = QCheckBox()
        self.update_check.setChecked(settings.check_for_updates)
        self._row(updates, "settings.updates.auto.label", "settings.updates.auto.hint", self.update_check)
        self.update_status = _text("fieldHint")
        self.update_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.check_now_button = button(text("settings.updates.check"), "secondary", "restart")
        self.check_now_button.clicked.connect(self.check_updates_requested)
        self.install_button = button(text("settings.updates.install"), "primary", "download")
        self.install_button.clicked.connect(self.install_update_requested)
        update_buttons = QWidget()
        update_layout = QHBoxLayout(update_buttons)
        update_layout.setContentsMargins(0, 0, 0, 0)
        update_layout.setSpacing(8)
        update_layout.addWidget(self.check_now_button)
        update_layout.addWidget(self.install_button)
        self._row(updates, "settings.updates.version", None, update_buttons, value=self.update_status)
        for control in (self.update_check, self.check_now_button, self.install_button):
            control.setEnabled(updates_available)
        self.install_button.hide()

        # Help
        help_section = self._section("settings.section.help", "info")
        self.setup_guide_button = button(text("settings.setup_guide"), "secondary")
        self.setup_guide_button.clicked.connect(self.setup_guide_requested)
        self._row(help_section, "settings.setup_guide.label", "settings.setup_guide.hint", self.setup_guide_button)
        self.logs_button = button(text("settings.logs.open"), "secondary", "folder")
        self.logs_button.clicked.connect(self._open_logs)
        self._row(help_section, "settings.logs.label", "settings.logs.hint", self.logs_button)
        self.about_button = button(text("settings.about"), "secondary")
        self.about_button.clicked.connect(self.about_requested)
        self._row(help_section, "settings.about.label", "settings.about.hint", self.about_button)

        self.cancel_button = secondary_button(text("settings.cancel"))
        self.cancel_button.clicked.connect(self.reject)
        self.save_button = primary_button(text("settings.save"), "check")
        self.save_button.clicked.connect(self.save)
        self.add_buttons(self.cancel_button, self.save_button)
        self._show_java()

    # --- layout helpers -------------------------------------------------------------------------

    def _section(self, title_key: str, icon_name: str) -> QVBoxLayout:
        """Add a titled group; return the layout its rows go into."""
        heading = QHBoxLayout()
        heading.setSpacing(8)
        tile = QLabel()
        tile.setPixmap(icons.pixmap(icon_name, theme.TEXT_SECONDARY, 16))
        tile.setFixedSize(16, 16)
        caption = QLabel(self._messages.text(title_key))
        caption.setObjectName("settingsSection")
        heading.addWidget(tile)
        heading.addWidget(caption, 1)
        self.body.addSpacing(6)
        self.body.addLayout(heading)
        group = QFrame()
        group.setObjectName("settingsGroup")
        rows = QVBoxLayout(group)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        self.body.addWidget(group)
        return rows

    def _row(
        self,
        rows: QVBoxLayout,
        title_key: str,
        hint_key: str | None,
        control: QWidget,
        *,
        value: QLabel | None = None,
    ) -> None:
        """Add one setting: title and description on the left, its control on the right."""
        row = QFrame()
        row.setObjectName("settingsRow")
        row.setProperty("first", rows.count() == 0)
        repolish(row)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(16)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        title = _text("settingTitle", self._messages.text(title_key))
        title.setBuddy(control)
        texts.addWidget(title)
        if value is not None:
            texts.addWidget(value)
        if hint_key is not None:
            hint = _text("fieldHint", self._messages.text(hint_key))
            texts.addWidget(hint)
            control.setAccessibleDescription(hint.text())
        control.setAccessibleName(title.text())
        layout.addLayout(texts, 1)
        if isinstance(control, QComboBox):
            # As wide as the longest choice, so a translated item is not cut off (2.1.1).
            control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            control.setMinimumWidth(CONTROL_WIDTH)
        elif isinstance(control, QSpinBox):
            control.setFixedWidth(CONTROL_WIDTH)
        layout.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        rows.addWidget(row)

    def _seconds(self, limits: tuple[int, int], value: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(*limits)
        spin.setSingleStep(10)
        spin.setSuffix(self._messages.text("settings.seconds"))
        spin.setValue(value)
        return spin

    # --- behaviour ------------------------------------------------------------------------------

    def choose_java(self) -> None:
        """Pick ``java.exe``; it is checked now and saved with the other settings."""
        path = self._pick_java(self)
        if not path:
            return
        if self._java is not None:
            try:
                self._java.check(path)  # validated now, applied when the settings are saved
            except InvalidJavaExecutable as error:
                self.show_error(render_message(self._messages, describe_error(error)))
                return
        self.show_error(None)
        self._java_executable = path
        self._show_java()

    def use_automatic_java(self) -> None:
        """Go back to automatic Java detection."""
        self._java_executable = None
        self._show_java()

    def refresh_java(self) -> None:
        """Detect Java again (it may have been installed meanwhile) and show the result."""
        self._show_java()

    def save(self) -> None:
        """Store the settings; close on success."""
        error = self._controller.update_settings(
            java_executable=self._java_executable,
            stop_timeout_seconds=self.stop_spin.value(),
            startup_timeout_seconds=self.startup_spin.value(),
            auto_restart=self.auto_restart_check.isChecked(),
            language=self.language_combo.currentData(),
            theme=self.theme_combo.currentData(),
            close_to_tray=self.tray_check.isChecked(),
            autostart_server=self.autostart_combo.currentData(),
            check_for_updates=self.update_check.isChecked(),
            notify_server=self.notify_server_check.isChecked(),
            notify_players=self.notify_players_check.isChecked(),
            notify_lag=self.notify_lag_check.isChecked(),
        )
        if error is not None:
            self.show_error(render_message(self._messages, error))
            return
        if self._launch_at_login is not None and self.login_check.isChecked() != self._login_was:
            try:
                self._launch_at_login.set_enabled(self.login_check.isChecked())
            except OSError as problem:
                self.show_error(self._messages.text("errors.launch_at_login", reason=str(problem)))
                return
        self.accept()

    def show_update_state(self, state: AppUpdateState, current_version: str) -> None:
        """Show the running version and what the last check or download found."""
        text = self._messages.text
        if state.checking:
            status = text("settings.updates.checking")
        elif state.downloading:
            status = text("settings.updates.downloading")
        elif state.error is not None:
            status = render_message(self._messages, state.error)
        elif state.release is not None:
            status = text("settings.updates.available", version=state.release.version, current=current_version)
        elif state.checked:
            status = text("settings.updates.latest", version=current_version)
        else:
            status = text("settings.updates.current", version=current_version)
        self.update_status.setText(status)
        release = state.release
        self.install_button.setVisible(release is not None)
        self.install_button.setEnabled(release is not None and not state.busy)
        if release is not None and not release.installable:
            self.install_button.setText(text("settings.updates.open_page"))
        else:
            self.install_button.setText(text("settings.updates.install"))
        self.check_now_button.setEnabled(self.update_check.isEnabled() and not state.busy)

    def _show_java(self) -> None:
        """Show which Java starts servers and whether it works."""
        text = self._messages.text
        self.java_label.setText(
            breakable(text("settings.java.custom", path=self._java_executable))
            if self._java_executable
            else text("settings.java.automatic_hint")
        )
        ready: bool | None = None
        if self._java is None:
            message = text("settings.java.unknown")
        elif self._java_executable:
            try:
                installation = self._java.check(self._java_executable)
            except InvalidJavaExecutable:
                ready, message = False, text("settings.java.invalid")
            else:
                ready, message = True, text("settings.java.found", major=installation.major_version)
        else:
            detected = self._java.status().installation
            if detected is None:
                ready, message = False, text("settings.java.missing")
            else:
                ready = True
                message = text("settings.java.found_at", major=detected.major_version, path=detected.executable)
        self.java_status.setText(breakable(message))
        color = theme.TEXT_MUTED if ready is None else (theme.ACCENT if ready else theme.WARNING_TEXT)
        self.java_status_icon.setPixmap(icons.pixmap("check" if ready else "alert", color, 16))
        self.java_status.setProperty("tone", "unknown" if ready is None else ("ok" if ready else "problem"))
        repolish(self.java_status)

    def _open(self) -> None:
        if self._open_folder is not None:
            self._open_folder(self._controller.servers_root)

    def _open_logs(self) -> None:
        folder = logs_folder(self._controller.servers_root)
        if self._open_folder is not None and folder.is_dir():
            self._open_folder(folder)
