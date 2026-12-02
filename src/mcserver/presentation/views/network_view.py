"""Network tab: where players connect, opening the port on the router, and a tunnel when ports stay closed."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mcserver.application.discord import DiscordSettings
from mcserver.application.public_access import AccessVerdict, PublicAccessStatus
from mcserver.application.server_address import ServerAddress
from mcserver.application.server_events import EventKind
from mcserver.presentation.controllers.network import TUNNEL_URL, NetworkState
from mcserver.presentation.errors import render_message
from mcserver.presentation.i18n import Messages
from mcserver.presentation.views.widgets import Banner, button, caption, icon_button, repolish, set_icon

DISCORD_EVENTS = (
    EventKind.STARTED,
    EventKind.STOPPED,
    EventKind.CRASHED,
    EventKind.PLAYER_JOINED,
    EventKind.PLAYER_LEFT,
    EventKind.LAGGING,
)
_CLOSED_VERDICTS = (AccessVerdict.NO_ROUTER, AccessVerdict.SHARED_ADDRESS, AccessVerdict.REFUSED)
"""Outcomes after which the tunnel is the way forward."""


def _hint(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("fieldHint")
    label.setWordWrap(True)
    return label


def _body(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def _set_kind(widget: QPushButton, kind: str, icon_name: str) -> None:
    """Switch a button between primary and secondary looks."""
    if widget.objectName() != f"{kind}Button":
        widget.setObjectName(f"{kind}Button")
        set_icon(widget, icon_name, kind)
        repolish(widget)


class NetworkView(QFrame):
    """Render ``NetworkState``; emits intents and never touches the network itself."""

    open_requested = Signal()
    close_requested = Signal()
    check_requested = Signal()
    copy_requested = Signal(str)
    open_url_requested = Signal(str)
    discord_save_requested = Signal(str, object)  # webhook address, frozenset[EventKind]
    discord_test_requested = Signal(str)

    def __init__(self, messages: Messages) -> None:
        """Build the empty view."""
        super().__init__()
        self.setProperty("card", True)
        self._messages = messages
        self._state = NetworkState()
        self._lan_address: str | None = None
        self._public_address: str | None = None
        text = messages.text

        # On this network.
        self.lan_label = _body()
        self.copy_lan_button = icon_button("copy", text("network.copy"))
        self.copy_lan_button.clicked.connect(lambda: self._copy(self._lan_address))
        lan_row = QHBoxLayout()
        lan_row.setSpacing(6)
        lan_row.addWidget(self.lan_label, 1)
        lan_row.addWidget(self.copy_lan_button, 0, Qt.AlignmentFlag.AlignTop)

        # From the internet.
        self.intro_label = _body()
        self.status_banner = Banner()
        self.public_caption = QLabel(text("network.public_address"))
        self.public_caption.setObjectName("serverSubtitle")
        self.public_value = QLabel()
        self.public_value.setObjectName("addressValue")
        self.public_value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy_public_button = icon_button("copy", text("network.copy"))
        self.copy_public_button.clicked.connect(lambda: self._copy(self._public_address))
        self.public_row = QWidget()
        public = QHBoxLayout(self.public_row)
        public.setContentsMargins(0, 0, 0, 0)
        public.setSpacing(6)
        public.addWidget(self.public_caption)
        public.addWidget(self.public_value)
        public.addWidget(self.copy_public_button)
        public.addStretch(1)
        self.open_button = button(text("network.open"), "primary", "check")
        self.open_button.clicked.connect(self.open_requested)
        self.close_button = button(text("network.close"), "secondary", "close")
        self.close_button.clicked.connect(self.close_requested)
        self.check_button = button(text("network.check"), "secondary", "search")
        self.check_button.clicked.connect(self.check_requested)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        for widget in (self.open_button, self.close_button, self.check_button):
            actions.addWidget(widget)
        actions.addStretch(1)
        self.working_label = _hint()
        self.working_bar = QProgressBar()
        self.working_bar.setTextVisible(False)
        self.working_bar.setFixedHeight(4)
        self.working_bar.setRange(0, 0)
        self.check_hint = _hint()
        self.security_hint = _hint(text("network.security"))
        self.firewall_hint = _hint(text("network.firewall"))

        # A tunnel when ports stay closed.
        self.tunnel_caption = caption(text("network.tunnel.caption"))
        self.tunnel_label = _body()
        self.tunnel_button = button(text("network.tunnel.open"), "secondary", "external")
        self.tunnel_button.setToolTip(TUNNEL_URL)
        self.tunnel_button.clicked.connect(lambda: self.open_url_requested.emit(TUNNEL_URL))
        self.manual_label = _hint()

        # Discord.
        self.discord_caption = caption(text("discord.caption"))
        self.discord_intro = _body(text("discord.intro"))
        self.discord_edit = QLineEdit()
        self.discord_edit.setPlaceholderText(text("discord.placeholder"))
        self.discord_edit.setAccessibleName(text("discord.address"))
        self.discord_edit.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.discord_checks: dict[EventKind, QCheckBox] = {}
        events_row = QHBoxLayout()
        events_row.setSpacing(12)
        for kind in DISCORD_EVENTS:
            check = QCheckBox(text(f"discord.event.{kind.value}"))
            self.discord_checks[kind] = check
            events_row.addWidget(check)
        events_row.addStretch(1)
        self.discord_save_button = button(text("discord.save"), "secondary", "check")
        self.discord_save_button.clicked.connect(self._on_discord_save)
        self.discord_test_button = button(text("discord.test"), "secondary", "external")
        self.discord_test_button.clicked.connect(
            lambda: self.discord_test_requested.emit(self.discord_edit.text().strip())
        )
        discord_actions = QHBoxLayout()
        discord_actions.setSpacing(8)
        discord_actions.addWidget(self.discord_save_button)
        discord_actions.addWidget(self.discord_test_button)
        discord_actions.addStretch(1)
        self.discord_hint = _hint(text("discord.privacy"))

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(8)
        layout.addWidget(caption(text("network.lan.caption")))
        layout.addLayout(lan_row)
        layout.addSpacing(10)
        layout.addWidget(caption(text("network.internet.caption")))
        layout.addWidget(self.intro_label)
        layout.addWidget(self.status_banner)
        layout.addWidget(self.public_row)
        layout.addLayout(actions)
        layout.addWidget(self.working_label)
        layout.addWidget(self.working_bar)
        layout.addWidget(self.check_hint)
        layout.addWidget(self.firewall_hint)
        layout.addWidget(self.security_hint)
        layout.addSpacing(10)
        layout.addWidget(self.tunnel_caption)
        layout.addWidget(self.tunnel_label)
        layout.addWidget(self.tunnel_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.manual_label)
        layout.addSpacing(10)
        layout.addWidget(self.discord_caption)
        layout.addWidget(self.discord_intro)
        layout.addWidget(self.discord_edit)
        layout.addLayout(events_row)
        layout.addLayout(discord_actions)
        layout.addWidget(self.discord_hint)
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

    def show_state(self, state: NetworkState) -> None:
        """Render ``state``."""
        self._state = state
        text = self._messages.text
        port = state.port
        if state.lan_host:
            self._lan_address = str(ServerAddress(state.lan_host, port))
            self.lan_label.setText(text("network.lan.text", address=self._lan_address))
        else:
            self._lan_address = None
            self.lan_label.setText(text("network.lan.none"))
        self.copy_lan_button.setVisible(self._lan_address is not None)
        self.intro_label.setText(text("network.internet.intro", port=port))

        status = state.status
        public = status.public_address if status is not None else None
        self._public_address = str(public) if public is not None else None
        if state.reachability is not None:
            self._public_address = str(state.reachability.address)
        self.public_value.setText(self._public_address or "")
        self.public_row.setVisible(self._public_address is not None)
        self._show_banner(state)

        self.open_button.setVisible(not (status is not None and status.is_open))
        self.open_button.setEnabled(state.can_open)
        self.close_button.setVisible(status is not None and status.is_open)
        self.close_button.setEnabled(state.can_close)
        self.check_button.setVisible(state.can_check_from_internet)
        self.check_button.setEnabled(state.can_check)
        self.check_hint.setVisible(state.can_check_from_internet)
        self.check_hint.setText(text("network.check.note" if state.server_active else "network.check.start_first"))
        self.working_label.setVisible(state.busy)
        self.working_bar.setVisible(state.busy)
        if state.working is not None:
            self.working_label.setText(text(f"network.working.{state.working}", port=port))

        self.tunnel_label.setText(text("network.tunnel.text", port=port))
        self.manual_label.setText(text("network.manual.text", port=port, lan_host=state.lan_host or "—"))
        self.manual_label.setVisible(state.lan_host is not None)
        # When ports stay closed, the tunnel becomes the main way forward and opening again a quiet retry.
        tunnel = self.suggests_tunnel
        _set_kind(self.tunnel_button, "primary" if tunnel else "secondary", "external")
        _set_kind(self.open_button, "secondary" if tunnel else "primary", "check")

    def _show_banner(self, state: NetworkState) -> None:
        text = self._messages.text
        if state.message is not None:
            self.status_banner.show_message(render_message(self._messages, state.message), state.tone)
            return
        if state.reachability is not None:
            reach = state.reachability
            key, tone = ("network.reach.yes", "success") if reach.reachable else ("network.reach.no", "error")
            self.status_banner.show_message(text(key, address=str(reach.address)), tone)
            return
        status = state.status
        if status is None:
            self.status_banner.clear()
            return
        message, tone = self._describe(status)
        self.status_banner.show_message(message, tone)

    def _describe(self, status: PublicAccessStatus) -> tuple[str, str]:
        text = self._messages.text
        router = status.router_name or text("network.router_unknown")
        if status.verdict is AccessVerdict.OPEN:
            if status.public_address is not None:
                return text("network.status.open", port=status.port, router=router, address=status.public_address), (
                    "success"
                )
            return text("network.status.open_unknown", port=status.port, router=router), "success"
        if status.verdict is AccessVerdict.SHARED_ADDRESS:
            return text("network.status.shared_address", address=status.public_host or "?"), "notice"
        if status.verdict is AccessVerdict.REFUSED:
            return text("network.status.refused", router=router, port=status.port, reason=status.reason or "?"), "error"
        if status.verdict is AccessVerdict.NO_ROUTER:
            return text("network.status.no_router"), "notice"
        return text("network.status.no_network"), "notice"

    def show_discord(self, settings: DiscordSettings | None) -> None:
        """Show a server's Discord settings (``None`` hides the section)."""
        widgets = (self.discord_caption, self.discord_intro, self.discord_edit, self.discord_save_button)
        for widget in (*widgets, self.discord_test_button, self.discord_hint, *self.discord_checks.values()):
            widget.setVisible(settings is not None)
        if settings is None:
            return
        self.discord_edit.setText(settings.webhook_url or "")
        for kind, check in self.discord_checks.items():
            check.setChecked(kind in settings.events)

    def _on_discord_save(self) -> None:
        events = frozenset(kind for kind, check in self.discord_checks.items() if check.isChecked())
        self.discord_save_requested.emit(self.discord_edit.text().strip(), events)

    @property
    def suggests_tunnel(self) -> bool:
        """Return whether the last outcome says ports stay closed (the tunnel is the way forward)."""
        state = self._state
        closed = state.status is not None and state.status.verdict in _CLOSED_VERDICTS
        unreachable = state.reachability is not None and not state.reachability.reachable
        return closed or unreachable

    def _copy(self, address: str | None) -> None:
        if address:
            self.copy_requested.emit(address)


__all__ = ["NetworkView"]
