"""Logs, crash reports and configs in a server folder, and the rules for editing them."""

from __future__ import annotations

import gzip
import os
from pathlib import Path
from typing import Any

import pytest

from mcserver.application.errors import ServerIsRunning
from mcserver.application.server_text_files import (
    ConfigChangedOnDisk,
    ServerTextFiles,
    TextFileKind,
    UnsupportedTextFile,
    crash_description,
)
from mcserver.domain.console_commands import suggestions
from mcserver.domain.diagnostics import FailureHint
from mcserver.infrastructure import text_files
from mcserver.infrastructure.server_data import ServerFolders
from mcserver.infrastructure.text_files import LocalTextFiles

CRASH = """---- Minecraft Crash Report ----
// Who set us up the TNT?

Time: 2026-12-02 12:00:00
Description: Exception in server tick loop

java.lang.OutOfMemoryError: Java heap space
"""


class Repository:
    def get(self, _server_id: str) -> Any:
        return type("Configuration", (), {"directory": "survival"})()


@pytest.fixture
def server(tmp_path: Path) -> Path:
    folder = tmp_path / "survival"
    (folder / "logs").mkdir(parents=True)
    (folder / "crash-reports").mkdir()
    (folder / "config").mkdir()
    (folder / "plugins" / "Essentials").mkdir(parents=True)
    (folder / "logs" / "latest.log").write_text("[12:00:00] [Server thread/INFO]: Done\n", encoding="utf-8")
    with gzip.open(folder / "logs" / "2026-12-01-1.log.gz", "wb") as handle:
        handle.write(b"old log line\n")
    (folder / "crash-reports" / "crash-2026-12-02.txt").write_text(CRASH, encoding="utf-8")
    (folder / "bukkit.yml").write_bytes(b"settings:\r\n  allow-end: true\r\n")
    (folder / "server.properties").write_text("motd=hi\n", encoding="utf-8")
    (folder / "whitelist.json").write_text("[]", encoding="utf-8")
    (folder / "config" / "paper-global.yml").write_text("a: 1\n", encoding="utf-8")
    (folder / "plugins" / "Essentials" / "config.yml").write_text("b: 2\n", encoding="utf-8")
    (folder / "plugins" / "Essentials.jar").write_bytes(b"PK")
    return folder


def files(tmp_path: Path, active: str | None = None) -> tuple[ServerTextFiles, LocalTextFiles]:
    store = LocalTextFiles(ServerFolders(tmp_path, Repository()))  # type: ignore[arg-type]
    return ServerTextFiles(store, lambda: active), store


def test_lists_show_logs_crashes_and_editable_configs_only(tmp_path: Path, server: Path) -> None:
    service, _store = files(tmp_path)
    assert {entry.name for entry in service.logs("survival")} == {
        "logs/latest.log",
        "logs/2026-12-01-1.log.gz",
        "crash-reports/crash-2026-12-02.txt",
    }
    assert [entry.name for entry in service.configs("survival")] == [
        "bukkit.yml",
        "config/paper-global.yml",
        "plugins/Essentials/config.yml",
    ]


def test_crash_reports_explain_themselves_and_gz_logs_open(tmp_path: Path, server: Path) -> None:
    service, _store = files(tmp_path)
    crash = next(entry for entry in service.logs("survival") if entry.kind is TextFileKind.CRASH_REPORT)
    shown = service.read_log("survival", crash)
    assert shown.description == "Exception in server tick loop" and shown.hint is FailureHint.OUT_OF_MEMORY
    old = next(entry for entry in service.logs("survival") if entry.name.endswith(".gz"))
    assert service.read_log("survival", old).text == "old log line\n"
    assert crash_description("no description here") == ""


def test_long_logs_show_their_end(tmp_path: Path, server: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (server / "logs" / "latest.log").write_text("x" * 100 + "THE END", encoding="utf-8")
    monkeypatch.setattr("mcserver.application.server_text_files.MAX_READ_BYTES", 20)
    service, _store = files(tmp_path)
    latest = next(entry for entry in service.logs("survival") if entry.name == "logs/latest.log")
    shown = service.read_log("survival", latest)
    assert shown.truncated and shown.text.endswith("THE END") and len(shown.text) == 20


def test_saving_keeps_a_backup_and_the_line_endings(tmp_path: Path, server: Path) -> None:
    service, _store = files(tmp_path)
    opened = service.read_config("survival", "bukkit.yml")
    assert opened.text == "settings:\n  allow-end: true\n"  # the editor sees LF
    service.save_config("survival", "bukkit.yml", "settings:\n  allow-end: false\n", opened.version)
    assert (server / "bukkit.yml").read_bytes() == b"settings:\r\n  allow-end: false\r\n"
    assert (server / "bukkit.yml.bak").read_bytes() == b"settings:\r\n  allow-end: true\r\n"


def test_saving_is_refused_while_running_or_after_another_change(tmp_path: Path, server: Path) -> None:
    running, _store = files(tmp_path, active="survival")
    opened = running.read_config("survival", "config/paper-global.yml")
    with pytest.raises(ServerIsRunning):
        running.save_config("survival", "config/paper-global.yml", "a: 2\n", opened.version)

    service, _store = files(tmp_path)
    (server / "config" / "paper-global.yml").write_text("a: 3 # by the server\n", encoding="utf-8")
    os.utime(server / "config" / "paper-global.yml", ns=(1, 1))
    with pytest.raises(ConfigChangedOnDisk):
        service.save_config("survival", "config/paper-global.yml", "a: 2\n", opened.version)
    assert "by the server" in (server / "config" / "paper-global.yml").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "name", ["../outside.yml", "server.properties", "whitelist.json", "plugins/Essentials.jar", "missing.yml"]
)
def test_only_listed_files_can_be_read_or_written(tmp_path: Path, server: Path, name: str) -> None:
    (tmp_path / "outside.yml").write_text("secret: 1\n", encoding="utf-8")
    service, store = files(tmp_path)
    with pytest.raises(UnsupportedTextFile):
        service.read_config("survival", name)
    with pytest.raises(UnsupportedTextFile):
        store.write_config("survival", name, "x")


def test_binary_and_huge_configs_are_refused(tmp_path: Path, server: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (server / "data.json").write_bytes(b"\x00\x01binary")
    service, _store = files(tmp_path)
    with pytest.raises(UnsupportedTextFile):
        service.read_config("survival", "data.json")
    monkeypatch.setattr("mcserver.application.server_text_files.MAX_CONFIG_BYTES", 5)
    with pytest.raises(UnsupportedTextFile):
        service.read_config("survival", "bukkit.yml")
    assert text_files.MAX_LISTED > 0


def test_command_suggestions_include_players() -> None:
    plain = suggestions()
    assert "save-all" in plain and "kick " in plain and not any("Steve" in item for item in plain)
    named = suggestions(["Steve", "alex", "Steve"])
    assert "kick Steve" in named and "gamemode creative alex" in named
    assert len(named) == len(set(named))
