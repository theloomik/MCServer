"""Console search, completion and player names; the Files tab (logs and the config editor)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pytestqt.qtbot import QtBot
from test_m2_gui import SURVIVAL, Setup

from mcserver.application.server_text_files import ServerTextFiles
from mcserver.infrastructure.server_data import ServerFolders
from mcserver.infrastructure.text_files import LocalTextFiles
from mcserver.presentation.controllers.console import ConsoleLine
from mcserver.presentation.i18n import messages_for
from mcserver.presentation.i18n.catalog import load_catalog
from mcserver.presentation.views.server_console_view import ServerConsoleView

MESSAGES = messages_for()


def line(text: str) -> ConsoleLine:
    return ConsoleLine(0, False, text)


def test_console_finds_highlights_and_suggests(qtbot: QtBot) -> None:
    console = ServerConsoleView(MESSAGES, True)
    qtbot.addWidget(console)
    console.show()
    console.append_lines(
        (line("[12:00] [Server thread/INFO]: Steve joined the game"), line("[12:01] [Server thread/INFO]: Done"))
    )
    console.find_button.click()
    assert console.find_bar.isVisible()
    console.find_bar.edit.setText("steve")
    assert console.find_bar.matches == 1
    assert console.find_bar.find_match()
    assert console.text.textCursor().selectedText().lower() == "steve"
    console.find_bar.close_bar()
    assert not console.find_bar.isVisible() and console.text.extraSelections() == []

    console.set_players(("Steve",))
    assert "kick Steve" in console.completer.model().stringList()  # type: ignore[attr-defined]
    console.append_lines((line("[12:02] [Server thread/INFO]: <Steve> hello Steve123"),))
    block = console.text.document().lastBlock()
    cursor = console.text.textCursor()
    text = block.text()
    cursor.setPosition(block.position() + text.index("Steve") + 1)
    assert (
        cursor.charFormat().foreground().color().name().lower() != console._normal.foreground().color().name().lower()
    )
    cursor.setPosition(block.position() + text.index("Steve123") + 1)
    assert cursor.charFormat().foreground().color().name() == console._normal.foreground().color().name()


class Repository:
    def get(self, _server_id: str) -> Any:
        return type("Configuration", (), {"directory": SURVIVAL.directory})()


def files_setup(qtbot: QtBot, root: Path) -> Setup:
    server = root / SURVIVAL.directory
    (server / "logs").mkdir(parents=True)
    (server / "logs" / "latest.log").write_text("[12:00] Done\n", encoding="utf-8")
    (server / "bukkit.yml").write_text("allow-end: true\n", encoding="utf-8")
    (server / "spigot.yml").write_text("x: 1\n", encoding="utf-8")
    service = ServerTextFiles(LocalTextFiles(ServerFolders(root, Repository())), lambda: None)  # type: ignore[arg-type]
    setup = Setup(qtbot, root, SURVIVAL, text_files=service)
    setup.select(0)
    controller = setup.window.files_controller
    qtbot.waitUntil(lambda: bool(controller.state.configs) and not controller.state.loading)
    return setup


def test_logs_and_configs_open_and_configs_save(qtbot: QtBot, tmp_path: Path) -> None:
    setup = files_setup(qtbot, tmp_path)
    view = setup.window.files_view
    controller = setup.window.files_controller
    assert view is not None and "files" in setup.dashboard.tab_keys

    view.log_list.setCurrentRow(0)
    qtbot.waitUntil(lambda: controller.state.log is not None)
    assert view.log_text.toPlainText() == "[12:00] Done\n"

    view._on_config_picked(view.config_list.item(0))
    qtbot.waitUntil(lambda: controller.state.config is not None)
    assert view.editor.toPlainText() == "allow-end: true\n" and not view.save_button.isEnabled()
    view.editor.setPlainText("allow-end: false\n")
    assert view.has_unsaved_changes and view.save_button.isEnabled()
    view.save_button.click()
    qtbot.waitUntil(lambda: not controller.busy and not view.has_unsaved_changes)
    assert (tmp_path / SURVIVAL.directory / "bukkit.yml").read_text(encoding="utf-8") == "allow-end: false\n"
    assert view.banner.text.text() == MESSAGES.text("files.saved", name="bukkit.yml")

    view.editor.setPlainText("changed again\n")
    view.revert_button.click()
    assert view.editor.toPlainText() == "allow-end: false\n"

    controller.set_active_server(SURVIVAL.server_id)
    view.editor.setPlainText("while running\n")
    assert not view.save_button.isEnabled()
    assert view.config_hint.text() == MESSAGES.text("files.configs.stop_to_save", name="bukkit.yml")


def test_unsaved_changes_are_not_dropped_without_asking(qtbot: QtBot, tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    setup = files_setup(qtbot, tmp_path)
    view = setup.window.files_view
    controller = setup.window.files_controller
    assert view is not None
    view._on_config_picked(view.config_list.item(0))
    qtbot.waitUntil(lambda: controller.state.config is not None)
    view.editor.setPlainText("unsaved\n")
    answers: list[str] = []
    monkeypatch.setattr(
        "mcserver.presentation.main_window.ask", lambda *args, **kwargs: answers.append("asked") or "cancel"
    )
    setup.window.request_open_config("spigot.yml")
    assert answers == ["asked"] and controller.state.config.name == "bukkit.yml"  # type: ignore[union-attr]
    monkeypatch.setattr("mcserver.presentation.main_window.ask", lambda *args, **kwargs: "discard")
    setup.window.request_open_config("spigot.yml")
    qtbot.waitUntil(lambda: controller.state.config is not None and controller.state.config.name == "spigot.yml")
    assert view.editor.toPlainText() == "x: 1\n"


def test_texts_exist_in_both_languages() -> None:
    english, ukrainian = load_catalog("en"), load_catalog("uk")
    keys = [key for key in english if key.startswith(("files.", "find."))]
    assert len(keys) > 25 and [key for key in keys if key not in ukrainian] == []
