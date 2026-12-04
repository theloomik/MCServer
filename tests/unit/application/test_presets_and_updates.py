"""Templates, optimised Java options and Paper/Purpur build updates (server types, part 2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from mcserver.application.errors import ServerIsRunning
from mcserver.application.jar_updates import JarUpdate, JarUpdates
from mcserver.application.server_catalog import ServerDownload, ServerType
from mcserver.domain.server_configuration import ServerConfiguration, validate_jvm_arguments
from mcserver.domain.server_presets import (
    OPTIMIZED_JVM_ARGUMENTS,
    TEMPLATES,
    template,
    uses_optimized_arguments,
    with_optimized_arguments,
)
from mcserver.domain.server_properties import validate_properties


def test_every_template_is_valid_server_properties() -> None:
    for preset in TEMPLATES:
        assert validate_properties(preset.properties) == dict(preset.properties)
    assert template("weak_pc").memory_mb == 2048
    assert template("no-such-template").key == "default" and not template("default").properties


def test_optimized_options_are_added_replaced_and_removed() -> None:
    validate_jvm_arguments(OPTIMIZED_JVM_ARGUMENTS)
    mine = ("-Dfile.encoding=UTF-8", "-XX:MaxGCPauseMillis=50")
    added = with_optimized_arguments(mine, True)
    assert uses_optimized_arguments(added) and "-Dfile.encoding=UTF-8" in added
    assert "-XX:MaxGCPauseMillis=50" not in added and added.count("-XX:+UseG1GC") == 1
    assert with_optimized_arguments(added, True) == added
    removed = with_optimized_arguments(added, False)
    assert removed == ("-Dfile.encoding=UTF-8",) and not uses_optimized_arguments(removed)


PAPER = ServerConfiguration(
    "survival", "survival", "paper-1.21.4-200.jar", 4096, server_type="paper", minecraft_version="1.21.4"
)


def paper_download(file_name: str = "paper-1.21.4-232.jar", stable: bool = True) -> ServerDownload:
    return ServerDownload(
        ServerType.PAPER, "1.21.4", file_name, "https://fill-data.papermc.io/x", 1, "sha256", "a", 21, stable
    )


@dataclass
class Harness:
    configuration: ServerConfiguration = PAPER
    download: ServerDownload = field(default_factory=paper_download)
    active: str | None = None
    steps: list[str] = field(default_factory=list)

    def get_server(self, _server_id: str) -> ServerConfiguration:
        return self.configuration

    def update_server(self, _server_id: str, *, jar_file: str) -> ServerConfiguration:
        self.steps.append(f"switch {jar_file}")
        self.configuration = ServerConfiguration(
            "survival", "survival", jar_file, 4096, server_type="paper", minecraft_version="1.21.4"
        )
        return self.configuration

    def resolve(self, server_type: ServerType, version: str) -> ServerDownload:
        self.steps.append(f"resolve {server_type.value} {version}")
        return self.download

    def download_file(self, download: ServerDownload, progress: Any = None, cancel: Any = None) -> str:
        self.steps.append(f"download {download.file_name}")
        return f"C:/cache/{download.file_name}"

    def create(
        self, server_id: str, note: str = "", progress: Any = None, kind: Any = None, cancel: Any = None
    ) -> None:
        self.steps.append(f"backup {note}")

    def install(self, directory: str, jar_file: str, source: str) -> None:
        self.steps.append(f"install {directory}/{jar_file}")

    def updates(self) -> JarUpdates:
        catalog = type("Catalog", (), {"resolve": self.resolve, "download": self.download_file})()
        backups = type("Backups", (), {"create": self.create})()
        return JarUpdates(self, catalog, backups, self.install, lambda: self.active)  # type: ignore[arg-type]


def test_a_newer_build_is_found_and_installed_after_a_backup() -> None:
    harness = Harness()
    updates = harness.updates()
    update = updates.check("survival")
    assert update == JarUpdate("survival", "paper-1.21.4-200.jar", harness.download)
    configuration = updates.apply(update)
    assert configuration.jar_file == "paper-1.21.4-232.jar"
    assert harness.steps == [
        "resolve paper 1.21.4",
        "backup before updating to paper-1.21.4-232.jar",
        "download paper-1.21.4-232.jar",
        "install survival/paper-1.21.4-232.jar",
        "switch paper-1.21.4-232.jar",
    ]


def test_no_update_for_the_same_build_an_experimental_one_or_other_types() -> None:
    assert Harness(download=paper_download("paper-1.21.4-200.jar")).updates().check("survival") is None
    assert Harness(download=paper_download(stable=False)).updates().check("survival") is None
    for configuration in (
        ServerConfiguration("s", "s", "server.jar", 2048, server_type="vanilla", minecraft_version="1.21.4"),
        ServerConfiguration("s", "s", "paper.jar", 2048, server_type="paper"),
        ServerConfiguration("s", "s", "my.jar", 2048),
    ):
        harness = Harness(configuration=configuration)
        assert harness.updates().check("s") is None and harness.steps == []


def test_a_running_server_is_not_updated() -> None:
    harness = Harness(active="survival")
    updates = harness.updates()
    update = updates.check("survival")
    assert update is not None
    with pytest.raises(ServerIsRunning):
        updates.apply(update)
    assert not any(step.startswith(("backup", "download")) for step in harness.steps)
