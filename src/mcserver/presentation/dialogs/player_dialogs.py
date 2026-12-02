"""Questions the Players tab asks: a player name (and a reason for bans and kicks), and confirmations."""

from __future__ import annotations

from typing import Protocol

from PySide6.QtWidgets import QWidget

from mcserver.domain.players import PlayerList
from mcserver.presentation.dialogs.confirm_dialog import Choice, ask, run_dialog
from mcserver.presentation.dialogs.prompt_dialog import PromptDialog, PromptField
from mcserver.presentation.i18n import Messages


class PlayerDialogs(Protocol):
    """Ask the user about player changes; tests replace it with answers."""

    def new_entry(self, kind: PlayerList) -> tuple[str, str] | None:
        """Return the name and reason (bans; otherwise empty) of a player to add, or ``None``."""

    def reason(self, action: str, name: str) -> str | None:
        """Return the reason to kick or ban ``name`` (may be empty), or ``None`` to cancel."""

    def confirm_remove(self, kind: PlayerList, name: str) -> bool:
        """Return whether ``name`` should be taken off ``kind``."""


class QtPlayerDialogs:
    """In-window pages for ``PlayerDialogs``."""

    def __init__(self, parent: QWidget, messages: Messages) -> None:
        """Show pages over ``parent``."""
        self._parent = parent
        self._messages = messages

    def new_entry(self, kind: PlayerList) -> tuple[str, str] | None:
        """Ask for a name, and a reason when banning."""
        text = self._messages.text
        fields = [PromptField("name", text("players.dialog.name"))]
        if kind is PlayerList.BANNED:
            fields.append(PromptField("reason", text("players.dialog.reason"), optional=True))
        values = self._prompt(text(f"players.dialog.add.{kind.value}"), fields, text(f"players.dialog.ok.{kind.value}"))
        return (values["name"], values.get("reason", "")) if values is not None else None

    def reason(self, action: str, name: str) -> str | None:
        """Ask for an optional reason to kick or ban ``name``."""
        text = self._messages.text
        values = self._prompt(
            text(f"players.dialog.{action}.title", name=name),
            [PromptField("reason", text("players.dialog.reason"), optional=True)],
            text(f"players.dialog.{action}.ok"),
        )
        return values.get("reason", "") if values is not None else None

    def confirm_remove(self, kind: PlayerList, name: str) -> bool:
        """Ask before taking ``name`` off a list."""
        text = self._messages.text
        answer = ask(
            self._parent,
            text(f"players.remove.title.{kind.value}", name=name),
            text(f"players.remove.text.{kind.value}", name=name),
            [Choice("cancel", text("dialog.cancel")), Choice("yes", text(f"players.remove.ok.{kind.value}"), "danger")],
            tone="danger",
            default="cancel",
        )
        return answer == "yes"

    def _prompt(self, title: str, fields: list[PromptField], ok_text: str) -> dict[str, str] | None:
        dialog = PromptDialog(title, fields, ok_text, self._messages.text("dialog.cancel"), self._parent)
        accepted = run_dialog(self._parent, dialog) == PromptDialog.DialogCode.Accepted
        values = dict(dialog.values)
        dialog.deleteLater()
        return values if accepted else None


__all__ = ["PlayerDialogs", "QtPlayerDialogs"]
