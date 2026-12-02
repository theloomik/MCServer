"""Players tab: online players, whitelist / operators / bans, and play-time statistics."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal, SignalInstance
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QProgressBar,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mcserver.application.player_stats import PlayerStatistics
from mcserver.domain.players import PlayerList, PlayerRecord
from mcserver.presentation.controllers.players import PlayersState
from mcserver.presentation.errors import render_message
from mcserver.presentation.i18n import Messages
from mcserver.presentation.views.charts import DayBars
from mcserver.presentation.views.widgets import Banner, button, caption

LISTS = (PlayerList.WHITELIST, PlayerList.OPERATORS, PlayerList.BANNED)
STAT_COLUMNS = ("player", "time", "sessions", "last_seen")
TABLE_ROW_HEIGHT = 34


def _hint(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("fieldHint")
    label.setWordWrap(True)
    return label


def _table(columns: int, headers: list[str], accessible_name: str) -> QTableWidget:
    table = QTableWidget(0, columns)
    table.setAccessibleName(accessible_name)
    table.setHorizontalHeaderLabels([header.upper() for header in headers])
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.verticalHeader().hide()
    table.setShowGrid(False)
    table.setFrameShape(QFrame.Shape.NoFrame)
    table.verticalHeader().setDefaultSectionSize(TABLE_ROW_HEIGHT)
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    for column in range(columns - 1):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(columns - 1, QHeaderView.ResizeMode.Stretch)
    table.setMinimumHeight(TABLE_ROW_HEIGHT * 3 + 30)
    return table


def format_duration(seconds: int) -> tuple[int, int]:
    """Return whole hours and the remaining minutes of ``seconds``."""
    hours, rest = divmod(max(0, seconds), 3600)
    return hours, rest // 60


class PlayersView(QFrame):
    """Render ``PlayersState``; emits intents and asks no questions itself."""

    add_requested = Signal(object)  # PlayerList
    remove_requested = Signal(object, str)  # PlayerList, name
    kick_requested = Signal(str)
    ban_requested = Signal(str)
    op_requested = Signal(str)
    whitelist_toggled = Signal(bool)
    refresh_requested = Signal()

    def __init__(self, messages: Messages) -> None:
        """Build the empty view."""
        super().__init__()
        self.setProperty("card", True)
        self._messages = messages
        self._state = PlayersState()
        self._records: dict[PlayerList, tuple[PlayerRecord, ...]] = {kind: () for kind in LISTS}
        text = messages.text

        self.banner = Banner()
        self.loading_bar = QProgressBar()
        self.loading_bar.setTextVisible(False)
        self.loading_bar.setFixedHeight(4)
        self.loading_bar.setRange(0, 0)
        self.loading_bar.hide()

        # Online now.
        self.online_caption = caption(text("players.online.caption", count=0))
        self.online_list = QListWidget()
        self.online_list.setAccessibleName(text("players.online.a11y"))
        self.online_list.setMaximumHeight(140)
        self.online_list.itemSelectionChanged.connect(self._update_buttons)
        self.online_empty = _hint()
        self.kick_button = button(text("players.kick"), "secondary", "close")
        self.kick_button.clicked.connect(lambda: self._emit_online(self.kick_requested))
        self.ban_online_button = button(text("players.ban"), "danger", "alert")
        self.ban_online_button.clicked.connect(lambda: self._emit_online(self.ban_requested))
        self.op_online_button = button(text("players.op"), "secondary", "check")
        self.op_online_button.clicked.connect(lambda: self._emit_online(self.op_requested))
        online_actions = QHBoxLayout()
        online_actions.setSpacing(8)
        for widget in (self.kick_button, self.ban_online_button, self.op_online_button):
            online_actions.addWidget(widget)
        online_actions.addStretch(1)
        self.refresh_button = button(text("players.refresh"), "ghost", "restart")
        self.refresh_button.clicked.connect(self.refresh_requested)
        online_actions.addWidget(self.refresh_button)

        # Access lists.
        self.whitelist_check = QCheckBox(text("players.whitelist_enabled"))
        self.whitelist_check.toggled.connect(self._on_whitelist_toggled)
        self.mode_hint = _hint()
        self.list_tabs = QTabWidget()
        self.list_tabs.setObjectName("playerLists")
        self.list_tabs.setDocumentMode(True)
        self.tables: dict[PlayerList, QTableWidget] = {}
        self.add_buttons: dict[PlayerList, QWidget] = {}
        self.remove_buttons: dict[PlayerList, QWidget] = {}
        for kind in LISTS:
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 8, 0, 0)
            page_layout.setSpacing(8)
            headers = [text("players.column.name"), text(f"players.column.detail.{kind.value}")]
            table = _table(2, headers, text(f"players.list.{kind.value}"))
            table.itemSelectionChanged.connect(self._update_buttons)
            add = button(text(f"players.add.{kind.value}"), "secondary", "plus")
            add.clicked.connect(lambda _checked=False, list_kind=kind: self.add_requested.emit(list_kind))
            remove = button(text(f"players.remove.{kind.value}"), "secondary", "trash")
            remove.clicked.connect(lambda _checked=False, list_kind=kind: self._emit_remove(list_kind))
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(add)
            row.addWidget(remove)
            row.addStretch(1)
            page_layout.addWidget(table)
            page_layout.addLayout(row)
            self.tables[kind] = table
            self.add_buttons[kind] = add
            self.remove_buttons[kind] = remove
            self.list_tabs.addTab(page, text(f"players.list.{kind.value}"))

        # Statistics.
        self.stats_table = _table(
            len(STAT_COLUMNS),
            [text(f"players.stats.column.{name}") for name in STAT_COLUMNS],
            text("players.stats.a11y"),
        )
        self.stats_empty = _hint(text("players.stats.empty"))
        self.peak_caption = _hint()
        self.peak_chart = DayBars()

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(8)
        layout.addWidget(self.banner)
        layout.addWidget(self.loading_bar)
        layout.addWidget(self.online_caption)
        layout.addWidget(self.online_list)
        layout.addWidget(self.online_empty)
        layout.addLayout(online_actions)
        layout.addSpacing(10)
        layout.addWidget(caption(text("players.access.caption")))
        layout.addWidget(self.whitelist_check)
        layout.addWidget(self.mode_hint)
        layout.addWidget(self.list_tabs)
        layout.addSpacing(10)
        layout.addWidget(caption(text("players.stats.caption")))
        layout.addWidget(self.peak_caption)
        layout.addWidget(self.peak_chart)
        layout.addWidget(self.stats_table)
        layout.addWidget(self.stats_empty)
        layout.addStretch(1)
        scroller = QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QFrame.Shape.NoFrame)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroller.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.addWidget(scroller)
        self.show_state(self._state)

    # --- rendering ----------------------------------------------------------------------------

    def show_state(self, state: PlayersState) -> None:
        """Render ``state``."""
        self._state = state
        text = self._messages.text
        if state.message is None:
            self.banner.clear()
        else:
            self.banner.show_message(render_message(self._messages, state.message), state.tone)
        self.loading_bar.setVisible(state.loading and state.overview is None)

        self.online_caption.setText(text("players.online.caption", count=len(state.online)).upper())
        selected = self.selected_online()
        self.online_list.clear()
        self.online_list.addItems(list(state.online))
        if selected in state.online:
            self.online_list.setCurrentRow(state.online.index(selected))
        self.online_list.setVisible(bool(state.online))
        self.online_empty.setText(text("players.online.none" if state.server_running else "players.online.stopped"))
        self.online_empty.setVisible(not state.online)

        overview = state.overview
        self.whitelist_check.blockSignals(True)
        self.whitelist_check.setChecked(overview is not None and overview.whitelist_enabled)
        self.whitelist_check.blockSignals(False)
        if overview is None:
            self.mode_hint.clear()
        elif overview.running:
            self.mode_hint.setText(text("players.mode.running"))
        else:
            self.mode_hint.setText(text("players.mode.online" if overview.online_mode else "players.mode.offline"))
        for kind in LISTS:
            records = overview.records(kind) if overview is not None else ()
            if records != self._records[kind]:
                self._fill(kind, records)
            self.list_tabs.setTabText(LISTS.index(kind), text(f"players.list_count.{kind.value}", count=len(records)))
        self._show_statistics(state.statistics)
        self._update_buttons()

    def _fill(self, kind: PlayerList, records: tuple[PlayerRecord, ...]) -> None:
        self._records[kind] = records
        table = self.tables[kind]
        table.setRowCount(len(records))
        for row, record in enumerate(records):
            if kind is PlayerList.OPERATORS:
                detail = self._messages.text("players.level", level=record.level or 4)
            elif kind is PlayerList.BANNED:
                detail = record.reason or self._messages.text("players.no_reason")
            else:
                detail = record.uuid
            for column, value in enumerate((record.name, detail)):
                table.setItem(row, column, QTableWidgetItem(value))

    def _show_statistics(self, statistics: PlayerStatistics | None) -> None:
        text = self._messages.text
        players = statistics.players if statistics is not None else ()
        self.stats_table.setRowCount(len(players))
        for row, totals in enumerate(players):
            hours, minutes = format_duration(totals.seconds)
            seen = (
                text("players.stats.online_now")
                if totals.online
                else datetime.fromtimestamp(totals.last_seen.timestamp()).strftime("%Y-%m-%d %H:%M")
            )
            values = (totals.name, text("players.stats.time", hours=hours, minutes=minutes), str(totals.sessions), seen)
            for column, value in enumerate(values):
                self.stats_table.setItem(row, column, QTableWidgetItem(value))
        self.stats_table.setVisible(bool(players))
        self.stats_empty.setVisible(not players)
        peaks = statistics.peaks if statistics is not None else ()
        best = max((peak.players for peak in peaks), default=0)
        self.peak_caption.setText(text("players.stats.peak", days=len(peaks), best=best))
        self.peak_chart.set_days(
            [peak.players for peak in peaks],
            [str(peak.day.day) for peak in peaks],
            ", ".join(text("players.stats.peak_day", day=peak.day.isoformat(), players=peak.players) for peak in peaks),
        )

    # --- selection and intents ----------------------------------------------------------------

    def selected_online(self) -> str | None:
        """Return the selected online player, if any."""
        item = self.online_list.currentItem()
        return item.text() if item is not None and item.isSelected() else None

    def selected_record(self, kind: PlayerList) -> PlayerRecord | None:
        """Return the selected entry of ``kind``, if any."""
        rows = self.tables[kind].selectionModel().selectedRows()
        records = self._records[kind]
        index = rows[0].row() if rows else -1
        return records[index] if 0 <= index < len(records) else None

    def _update_buttons(self) -> None:
        state = self._state
        online = self.selected_online() is not None and state.can_act_on_online
        for widget in (self.kick_button, self.ban_online_button, self.op_online_button):
            widget.setEnabled(online)
            widget.setVisible(state.server_running)
        self.whitelist_check.setEnabled(state.can_change)
        for kind in LISTS:
            self.add_buttons[kind].setEnabled(state.can_change)
            self.remove_buttons[kind].setEnabled(state.can_change and self.selected_record(kind) is not None)
        self.refresh_button.setEnabled(state.server_id is not None and not state.loading)

    def _emit_online(self, signal: SignalInstance) -> None:
        name = self.selected_online()
        if name is not None:
            signal.emit(name)

    def _emit_remove(self, kind: PlayerList) -> None:
        record = self.selected_record(kind)
        if record is not None:
            self.remove_requested.emit(kind, record.name)

    def _on_whitelist_toggled(self, checked: bool) -> None:
        self.whitelist_toggled.emit(checked)


__all__ = ["PlayersView", "format_duration"]
