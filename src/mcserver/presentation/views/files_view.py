"""Files tab: logs and crash reports (read-only, with the known cause), and the config editor."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mcserver.application.server_text_files import TextFile, TextFileKind
from mcserver.presentation.controllers.files import FilesState
from mcserver.presentation.errors import render_message
from mcserver.presentation.i18n import Messages
from mcserver.presentation.views.find_bar import FindBar
from mcserver.presentation.views.widgets import Banner, button, panel_bar

FILE_ROLE = Qt.ItemDataRole.UserRole


def _mono(editor: QPlainTextEdit) -> None:
    editor.setObjectName("codeView")  # monospace, from the theme
    editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    editor.setFrameShape(QFrame.Shape.NoFrame)


def _file_list(accessible_name: str) -> QListWidget:
    files = QListWidget()
    files.setAccessibleName(accessible_name)
    files.setMinimumWidth(160)
    files.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    return files


class FilesView(QFrame):
    """Render ``FilesState``; emits intents and asks no questions itself."""

    log_requested = Signal(object)  # TextFile
    config_requested = Signal(str)
    save_requested = Signal(str)
    revert_requested = Signal()
    refresh_requested = Signal()

    def __init__(self, messages: Messages) -> None:
        """Build the empty view."""
        super().__init__()
        self.setProperty("card", True)
        self._messages = messages
        self._state = FilesState()
        self._config_generation = -1
        self._saved_text = ""
        text = messages.text

        self.banner = Banner()
        self.sections = QTabWidget()
        self.sections.setObjectName("fileSections")
        self.sections.setDocumentMode(True)
        refresh = button(text("files.refresh"), "ghost", "restart")
        refresh.clicked.connect(self.refresh_requested)
        self.refresh_button = refresh
        self.sections.setCornerWidget(refresh, Qt.Corner.TopRightCorner)

        # Logs.
        self.log_list = _file_list(text("files.logs.a11y"))
        self.log_list.currentItemChanged.connect(self._on_log_picked)
        self.log_hint = Banner()
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setAccessibleName(text("files.logs.text_a11y"))
        _mono(self.log_text)
        self.log_text.setPlaceholderText(text("files.logs.pick"))
        logs_page = QWidget()
        self.log_find = FindBar(self.log_text, messages, logs_page)
        log_side = QWidget()
        log_column = QVBoxLayout(log_side)
        log_column.setContentsMargins(0, 0, 0, 0)
        log_column.setSpacing(6)
        log_column.addWidget(self.log_hint)
        log_column.addWidget(self.log_find)
        log_column.addWidget(self.log_text, 1)
        self.logs_empty = QLabel(text("files.logs.empty"))
        self.logs_empty.setObjectName("emptyText")
        self.logs_empty.setWordWrap(True)
        split = QSplitter()
        split.addWidget(self.log_list)
        split.addWidget(log_side)
        split.setStretchFactor(1, 1)
        split.setSizes([240, 600])
        logs_layout = QVBoxLayout(logs_page)
        logs_layout.setContentsMargins(12, 10, 12, 12)
        logs_layout.addWidget(self.logs_empty)
        logs_layout.addWidget(split, 1)
        self.sections.addTab(logs_page, text("files.logs.tab"))

        # Configs.
        self.config_list = _file_list(text("files.configs.a11y"))
        self.config_list.itemActivated.connect(self._on_config_picked)
        self.config_list.itemClicked.connect(self._on_config_picked)
        self.config_hint = QLabel()
        self.config_hint.setObjectName("fieldHint")
        self.config_hint.setWordWrap(True)
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName(text("files.configs.editor_a11y"))
        self.editor.setPlaceholderText(text("files.configs.pick"))
        self.editor.setTabChangesFocus(False)
        _mono(self.editor)
        self.editor.textChanged.connect(self._update_buttons)
        configs_page = QWidget()
        self.config_find = FindBar(self.editor, messages, configs_page)
        self.save_button = button(text("files.save"), "primary", "save")
        self.save_button.clicked.connect(lambda: self.save_requested.emit(self.editor.toPlainText()))
        self.revert_button = button(text("files.revert"), "secondary", "restart")
        self.revert_button.clicked.connect(self.revert_requested)
        save_shortcut = QShortcut(QKeySequence.StandardKey.Save, configs_page)
        save_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        save_shortcut.activated.connect(self._save_shortcut)
        editor_side = QWidget()
        editor_column = QVBoxLayout(editor_side)
        editor_column.setContentsMargins(0, 0, 0, 0)
        editor_column.setSpacing(6)
        editor_column.addWidget(self.config_find)
        editor_column.addWidget(self.editor, 1)
        actions_bar, actions = panel_bar("bottom")
        actions.addStretch(1)
        actions.addWidget(self.revert_button)
        actions.addWidget(self.save_button)
        editor_column.addWidget(self.config_hint)
        editor_column.addWidget(actions_bar)
        self.configs_empty = QLabel(text("files.configs.empty"))
        self.configs_empty.setObjectName("emptyText")
        self.configs_empty.setWordWrap(True)
        config_split = QSplitter()
        config_split.addWidget(self.config_list)
        config_split.addWidget(editor_side)
        config_split.setStretchFactor(1, 1)
        config_split.setSizes([240, 600])
        configs_layout = QVBoxLayout(configs_page)
        configs_layout.setContentsMargins(12, 10, 12, 12)
        configs_layout.addWidget(self.configs_empty)
        configs_layout.addWidget(config_split, 1)
        self.sections.addTab(configs_page, text("files.configs.tab"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(6)
        banner_row = QHBoxLayout()
        banner_row.setContentsMargins(12, 8, 12, 0)
        banner_row.addWidget(self.banner)
        layout.addLayout(banner_row)
        layout.addWidget(self.sections, 1)
        self.show_state(self._state)

    # --- state ----------------------------------------------------------------------------------

    @property
    def has_unsaved_changes(self) -> bool:
        """Return whether the editor holds text that differs from the file."""
        return self._state.config is not None and self.editor.toPlainText() != self._saved_text

    def show_state(self, state: FilesState) -> None:
        """Render ``state``."""
        self._state = state
        text = self._messages.text
        if state.message is None:
            self.banner.clear()
        else:
            self.banner.show_message(render_message(self._messages, state.message), state.tone)
        self._fill(self.log_list, state.logs, state.log.name if state.log else None)
        self._fill(self.config_list, state.configs, state.config.name if state.config else None)
        self.logs_empty.setVisible(not state.logs and not state.loading)
        self.configs_empty.setVisible(not state.configs and not state.loading)
        self._show_log(state)
        if state.config is not None and state.config_generation != self._config_generation:
            self._config_generation = state.config_generation
            self._saved_text = state.config.text
            self.editor.setPlainText(state.config.text)
        elif state.config is not None:
            self._saved_text = state.config.text  # after a save the file holds the editor's text
        if state.config is None:
            self.config_hint.setText(text("files.configs.pick"))
        elif state.server_active:
            self.config_hint.setText(text("files.configs.stop_to_save", name=state.config.name))
        else:
            self.config_hint.setText(text("files.configs.editing", name=state.config.name))
        self.editor.setReadOnly(state.config is None)
        self.refresh_button.setEnabled(state.server_id is not None and not state.loading)
        self._update_buttons()

    def _show_log(self, state: FilesState) -> None:
        log = state.log
        if log is None:
            self.log_hint.clear()
            return
        if self.log_text.property("shownLog") != (log.name, len(log.text)):
            self.log_text.setPlainText(log.text)
            self.log_text.setProperty("shownLog", (log.name, len(log.text)))
            self.log_text.verticalScrollBar().setValue(self.log_text.verticalScrollBar().maximum())
        text = self._messages.text
        parts: list[str] = []
        if log.description:
            parts.append(text("files.logs.crash", description=log.description))
        if log.hint is not None:
            parts.append(text(f"hint.{log.hint.value}"))
        if log.truncated:
            parts.append(text("files.logs.truncated"))
        if parts:
            tone = "error" if log.description or log.hint is not None else "info"
            self.log_hint.show_message(" ".join(parts), tone)
        else:
            self.log_hint.clear()

    def _fill(self, widget: QListWidget, files: tuple[TextFile, ...], current: str | None) -> None:
        names = tuple(entry.name for entry in files)
        if widget.property("names") != names:
            widget.blockSignals(True)
            widget.clear()
            for entry in files:
                item = QListWidgetItem(self._label(entry))
                item.setData(FILE_ROLE, entry)
                item.setToolTip(entry.name)
                widget.addItem(item)
            widget.setProperty("names", names)
            widget.blockSignals(False)
        for row in range(widget.count()):
            item = widget.item(row)
            if item.data(FILE_ROLE).name == current:
                widget.blockSignals(True)
                widget.setCurrentRow(row)
                widget.blockSignals(False)

    def _label(self, entry: TextFile) -> str:
        when = datetime.fromtimestamp(entry.modified_at).strftime("%Y-%m-%d %H:%M")
        if entry.kind is TextFileKind.CRASH_REPORT:
            return self._messages.text("files.logs.crash_item", name=entry.name.split("/")[-1], time=when)
        if entry.kind is TextFileKind.LOG:
            return self._messages.text("files.logs.item", name=entry.name.split("/")[-1], time=when)
        return entry.name

    def _update_buttons(self) -> None:
        dirty = self.has_unsaved_changes
        self.save_button.setEnabled(dirty and self._state.can_save)
        self.revert_button.setEnabled(dirty and not self._state.busy)

    # --- intents --------------------------------------------------------------------------------

    def _on_log_picked(self, item: QListWidgetItem | None, _previous: object = None) -> None:
        if item is not None:
            self.log_requested.emit(item.data(FILE_ROLE))

    def _on_config_picked(self, item: QListWidgetItem) -> None:
        entry = item.data(FILE_ROLE)
        if self._state.config is None or entry.name != self._state.config.name:
            self.config_requested.emit(entry.name)

    def _save_shortcut(self) -> None:
        if self.save_button.isEnabled():
            self.save_requested.emit(self.editor.toPlainText())

    def revert(self) -> None:
        """Put the file's text back into the editor."""
        self.editor.setPlainText(self._saved_text)


__all__ = ["FilesView"]
