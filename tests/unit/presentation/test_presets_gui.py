"""Templates in the Create dialog, optimised Java options in Edit, and the build update notice."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fakes import InMemoryRepository, MemoryFilesystem, creation_for, management_for
from pytestqt.qtbot import QtBot
from test_m2_gui import SURVIVAL, Setup

from mcserver.application.jar_updates import JarUpdate
from mcserver.application.server_catalog import ServerDownload, ServerType
from mcserver.domain.server_configuration import ServerConfiguration
from mcserver.domain.server_presets import OPTIMIZED_JVM_ARGUMENTS
from mcserver.presentation.controllers.server_creation import CreationForm, ServerCreationController
from mcserver.presentation.i18n import messages_for
from mcserver.presentation.i18n.catalog import load_catalog
from mcserver.presentation.workers import BackgroundRunner

MESSAGES = messages_for()


class Properties:
    def __init__(self) -> None:
        self.saved: list[tuple[str, dict[str, str]]] = []

    def save(self, server_id: str, changes: Any) -> bool:
        self.saved.append((server_id, dict(changes)))
        return False


def test_a_template_is_written_after_the_server_is_created(qtbot: QtBot) -> None:
    repository = InMemoryRepository()
    properties = Properties()
    controller = ServerCreationController(
        creation_for(repository, MemoryFilesystem()),
        management_for(repository),
        BackgroundRunner(),
        properties=properties,  # type: ignore[arg-type]
    )
    controller.begin()
    created: list[ServerConfiguration] = []
    controller.created.connect(created.append)
    form = CreationForm("friends", "friends", r"C:\x\paper.jar", 4096, True, template="survival_friends")
    assert controller.submit(form)
    qtbot.waitUntil(lambda: bool(created))
    ((server_id, values),) = properties.saved
    assert server_id == "friends" and values["white-list"] == "true" and values["max-players"] == "10"


def test_the_create_dialog_offers_templates_that_set_memory(qtbot: QtBot, tmp_path: Path) -> None:
    setup = Setup(qtbot, tmp_path, SURVIVAL)
    setup.window.open_create_dialog()
    dialog = setup.window.create_dialog
    assert dialog is not None
    dialog.template_combo.setCurrentIndex(dialog.template_combo.findData("weak_pc"))
    assert dialog.form().template == "weak_pc"
    assert dialog.template_hint.text() == MESSAGES.text("create.template.hint.weak_pc")
    assert dialog.memory_slider.value_mb() == 2048


def test_edit_adds_and_removes_the_optimised_java_options(qtbot: QtBot, tmp_path: Path) -> None:
    setup = Setup(qtbot, tmp_path, SURVIVAL)
    setup.select(0)
    setup.window.open_edit_dialog()
    dialog = setup.window.edit_dialog
    assert dialog is not None and not dialog.optimize_check.isChecked()
    dialog.optimize_check.setChecked(True)
    assert all(argument in dialog.jvm_edit.text() for argument in OPTIMIZED_JVM_ARGUMENTS)
    dialog.save()
    qtbot.waitUntil(lambda: setup.repository.get(SURVIVAL.server_id).jvm_arguments[:1] == ("-XX:+UseG1GC",))
    setup.window.open_edit_dialog()
    again = setup.window.edit_dialog
    assert again is not None and again.optimize_check.isChecked()
    again.optimize_check.setChecked(False)
    assert again.jvm_edit.text() == ""


class Updates:
    def __init__(self, update: JarUpdate | None) -> None:
        self.update = update
        self.applied: list[JarUpdate] = []

    @staticmethod
    def can_update(configuration: ServerConfiguration) -> bool:
        return True

    def check(self, server_id: str) -> JarUpdate | None:
        return self.update

    def apply(self, update: JarUpdate) -> ServerConfiguration:
        self.applied.append(update)
        return SURVIVAL


def test_the_dashboard_offers_a_newer_build(qtbot: QtBot, tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    download = ServerDownload(ServerType.PAPER, "1.21.4", "paper-1.21.4-232.jar", "u", None, "sha256", "a", 21)
    updates = Updates(JarUpdate(SURVIVAL.server_id, SURVIVAL.jar_file, download))
    setup = Setup(qtbot, tmp_path, SURVIVAL, jar_updates=updates)
    setup.select(0)
    banner = setup.dashboard.update_banner
    qtbot.waitUntil(lambda: not banner.isHidden())
    assert "paper-1.21.4-232.jar" in banner.text.text().replace("\u200b", "")
    monkeypatch.setattr("mcserver.presentation.main_window.ask", lambda *args, **kwargs: "update")
    banner.action.click()
    qtbot.waitUntil(lambda: bool(updates.applied) and not setup.window.updates_controller.busy)
    assert banner.isHidden()


def test_texts_exist_in_both_languages() -> None:
    english, ukrainian = load_catalog("en"), load_catalog("uk")
    keys = [key for key in english if key.startswith(("create.template", "updates.", "edit.optimize", "catalog."))]
    assert len(keys) > 30 and [key for key in keys if key not in ukrainian] == []
