"""Tests for the servers folder location shared with the legacy application."""

from pathlib import Path

import pytest

from mcserver.presentation.paths import servers_root


def test_packaged_app_uses_local_app_data(tmp_path: Path) -> None:
    root = servers_root(frozen=True, environ={"LOCALAPPDATA": str(tmp_path / "Local")})

    assert root == (tmp_path / "Local" / "MCServer" / "servers").resolve()


def test_packaged_app_falls_back_to_home_app_data(tmp_path: Path) -> None:
    root = servers_root(frozen=True, environ={}, home=tmp_path)

    assert root == (tmp_path / "AppData" / "Local" / "MCServer" / "servers").resolve()


def test_development_run_uses_minecraft_servers_in_working_directory(tmp_path: Path) -> None:
    assert servers_root(frozen=False, cwd=tmp_path) == (tmp_path / "minecraft_servers").resolve()


def test_a_development_run_defaults_to_the_working_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The folder MCServer 0.9.1 used too, so servers made with it are found (its code is gone since 2.1.3)."""
    monkeypatch.chdir(tmp_path)

    assert servers_root(frozen=False) == (tmp_path / "minecraft_servers").resolve()


def test_does_not_create_the_folder(tmp_path: Path) -> None:
    servers_root(frozen=False, cwd=tmp_path)

    assert not (tmp_path / "minecraft_servers").exists()
