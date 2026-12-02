"""Find in a text view: every match highlighted, Enter / Shift+Enter to move between them."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QKeyEvent, QKeySequence, QShortcut, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QTextEdit, QWidget

from mcserver.presentation import theme
from mcserver.presentation.i18n import Messages
from mcserver.presentation.views.widgets import icon_button

MAX_HIGHLIGHTS = 2000
"""More matches than this are counted but not all highlighted (keeps huge logs fast)."""


class _FindEdit(QLineEdit):
    def __init__(self, bar: FindBar) -> None:
        super().__init__()
        self._bar = bar

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt override)
        """Enter: next match; Shift+Enter: previous; Escape: close."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._bar.find_match(backward=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return
        if event.key() == Qt.Key.Key_Escape:
            self._bar.close_bar()
            return
        super().keyPressEvent(event)


class FindBar(QFrame):
    """A slim search row for ``target``; hidden until ``open_bar`` (Ctrl+F in the owner)."""

    def __init__(self, target: QPlainTextEdit, messages: Messages, owner: QWidget) -> None:
        """Search in ``target``; Ctrl+F anywhere inside ``owner`` opens the bar."""
        super().__init__()
        self.setObjectName("findBar")
        self._target = target
        self._messages = messages
        self.matches = 0
        self.edit = _FindEdit(self)
        self.edit.setPlaceholderText(messages.text("find.placeholder"))
        self.edit.setAccessibleName(messages.text("find.placeholder"))
        self.edit.textChanged.connect(self._highlight)
        self.count_label = QLabel()
        self.count_label.setObjectName("fieldHint")
        self.previous_button = icon_button("chevron-up", messages.text("find.previous"))
        self.previous_button.clicked.connect(lambda: self.find_match(backward=True))
        self.next_button = icon_button("chevron-down", messages.text("find.next"))
        self.next_button.clicked.connect(lambda: self.find_match())
        self.close_button = icon_button("close", messages.text("find.close"))
        self.close_button.clicked.connect(self.close_bar)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(6)
        row.addWidget(self.edit, 1)
        row.addWidget(self.count_label)
        row.addWidget(self.previous_button)
        row.addWidget(self.next_button)
        row.addWidget(self.close_button)
        shortcut = QShortcut(QKeySequence.StandardKey.Find, owner)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.open_bar)
        # New console lines arrive in bursts: highlight again once they settle, not on every batch.
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(300)
        self._refresh.timeout.connect(self._highlight)
        target.document().contentsChanged.connect(self._refresh_if_open)
        self.hide()

    def open_bar(self) -> None:
        """Show the bar with the current selection (if any) as the search text."""
        selected = self._target.textCursor().selectedText()
        if selected and " " not in selected:
            self.edit.setText(selected)
        self.show()
        self.edit.setFocus()
        self.edit.selectAll()
        self._highlight()

    def close_bar(self) -> None:
        """Hide the bar and remove the highlights."""
        self.hide()
        self._target.setExtraSelections([])
        self._target.setFocus()

    def find_match(self, backward: bool = False) -> bool:
        """Select the next (or previous) match, wrapping around; return whether there is one."""
        needle = self.edit.text()
        if not needle:
            return False
        flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
        if self._target.find(needle, flags):
            return True
        cursor = self._target.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
        self._target.setTextCursor(cursor)
        return self._target.find(needle, flags)

    def _refresh_if_open(self) -> None:
        if self.isVisible() and self.edit.text():
            self._refresh.start()

    def _highlight(self) -> None:
        needle = self.edit.text()
        selections: list[QTextEdit.ExtraSelection] = []
        count = 0
        if needle:
            style = QTextCharFormat()
            color = QColor(theme.ACCENT)
            color.setAlpha(90)
            style.setBackground(color)
            document = self._target.document()
            cursor = document.find(needle)
            while not cursor.isNull():
                count += 1
                if count <= MAX_HIGHLIGHTS:
                    selection = QTextEdit.ExtraSelection()
                    selection.cursor = cursor
                    selection.format = style
                    selections.append(selection)
                cursor = document.find(needle, cursor)
        self.matches = count
        self._target.setExtraSelections(selections)
        if needle:
            self.count_label.setText(self._messages.text("find.count", count=count))
        else:
            self.count_label.clear()
        for widget in (self.previous_button, self.next_button):
            widget.setEnabled(count > 0)


__all__ = ["FindBar"]
