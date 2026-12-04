"""Purpur, Fabric and NeoForge: catalogs, downloads without SHA checksums, args-file launch and the installer."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from mcserver.application.server_catalog import CatalogUnavailable, DownloadFailed, ServerDownload, ServerType
from mcserver.application.server_installers import ServerInstallFailed
from mcserver.domain.errors import InvalidServerConfiguration
from mcserver.domain.server_configuration import ServerConfiguration
from mcserver.infrastructure import neoforge_installer
from mcserver.infrastructure.neoforge_installer import NeoForgeInstaller
from mcserver.infrastructure.process_runner import MinecraftProcessConfig
from mcserver.infrastructure.server_catalog_http import (
    FABRIC_META,
    NEOFORGE_MAVEN,
    PURPUR_PROJECT,
    DownloadCache,
    FabricCatalog,
    NeoForgeCatalog,
    PurpurCatalog,
    neoforge_minecraft_version,
)
from mcserver.infrastructure.server_configuration_store import JsonServerConfigurationRepository

MD5 = "e3832b46efa4a2a56d31bc7ce26df6f0"
SHA256 = "59c2e0cc29382afba2935f8314e42d5f4ce8b22b361a7ed27a15cedcd21a7309"
METADATA = """<metadata><versioning><versions>
<version>21.1.200</version><version>21.1.268</version><version>21.4.10-beta</version>
<version>26.1.2.128</version><version>26.3.0.118-beta</version><version>26.3.0.119</version>
<version>not-a-version</version></versions></versioning></metadata>"""


class FakeClient:
    def __init__(self, answers: dict[str, Any], body: bytes = b"") -> None:
        self.answers = answers
        self.body = body
        self.urls: list[str] = []

    def get_json(self, url: str) -> Any:
        self.urls.append(url)
        return self.answers[url]

    def get_text(self, url: str) -> str:
        self.urls.append(url)
        return str(self.answers[url])

    def stream(self, url: str) -> Iterator[bytes]:
        self.urls.append(url)
        yield self.body


def jar_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("META-INF/MANIFEST.MF", "Main-Class: x\n")
    return buffer.getvalue()


def test_purpur_lists_newest_first_and_pins_the_build() -> None:
    client = FakeClient(
        {
            PURPUR_PROJECT: {"versions": ["1.21.4", "26.3"]},
            f"{PURPUR_PROJECT}/26.3/latest": {"build": "2661", "result": "SUCCESS", "md5": MD5.upper()},
        }
    )
    catalog = PurpurCatalog(client)  # type: ignore[arg-type]
    assert [version.version for version in catalog.versions()] == ["26.3", "1.21.4"]
    download = catalog.resolve("26.3")
    assert download.url == f"{PURPUR_PROJECT}/26.3/2661/download"
    assert (download.checksum_algorithm, download.checksum, download.file_name) == ("md5", MD5, "purpur-26.3-2661.jar")
    with pytest.raises(CatalogUnavailable):
        catalog.resolve("../etc")


def test_fabric_uses_the_newest_stable_loader_and_installer() -> None:
    client = FakeClient(
        {
            f"{FABRIC_META}/game": [{"version": "26.4-pre-1", "stable": False}, {"version": "26.3", "stable": True}],
            f"{FABRIC_META}/loader": [
                {"version": "0.21.0-beta", "stable": False},
                {"version": "0.20.1", "stable": True},
            ],
            f"{FABRIC_META}/installer": [{"version": "1.1.2", "stable": True}],
        }
    )
    catalog = FabricCatalog(client)  # type: ignore[arg-type]
    assert [(version.version, version.stable) for version in catalog.versions()] == [
        ("26.4-pre-1", False),
        ("26.3", True),
    ]
    download = catalog.resolve("26.3")
    assert download.url == f"{FABRIC_META}/loader/26.3/0.20.1/1.1.2/server/jar"
    assert download.checksum_algorithm == "none" and download.loader_version == "0.20.1"


@pytest.mark.parametrize(
    ("neoforge", "minecraft"),
    [
        ("21.1.268", "1.21.1"),
        ("21.0.167", "1.21"),
        ("20.4.237", "1.20.4"),
        ("26.3.0.119", "26.3"),
        ("26.1.2.128", "26.1.2"),
        ("21.4.10-beta", "1.21.4"),
        ("broken", None),
    ],
)
def test_neoforge_versions_map_to_minecraft(neoforge: str, minecraft: str | None) -> None:
    assert neoforge_minecraft_version(neoforge) == minecraft


def test_neoforge_offers_the_newest_build_per_minecraft_version() -> None:
    installer = f"{NEOFORGE_MAVEN}/26.3.0.119/neoforge-26.3.0.119-installer.jar"
    client = FakeClient({f"{NEOFORGE_MAVEN}/maven-metadata.xml": METADATA, f"{installer}.sha256": SHA256 + "\n"})
    catalog = NeoForgeCatalog(client)  # type: ignore[arg-type]
    versions = catalog.versions()
    assert [(version.version, version.stable) for version in versions] == [
        ("26.3", True),
        ("26.1.2", True),
        ("1.21.4", False),
        ("1.21.1", True),
    ]
    download = catalog.resolve("26.3")
    assert download.installer and download.url == installer and download.checksum == SHA256
    assert download.file_name == "neoforge-26.3.0.119-installer.jar"
    with pytest.raises(CatalogUnavailable):
        catalog.resolve("1.7.10")


def download_of(algorithm: str, checksum: str, name: str = "server.jar") -> ServerDownload:
    return ServerDownload(
        ServerType.PURPUR, "26.3", name, "https://api.purpurmc.org/x", None, algorithm, checksum, None
    )


def test_md5_and_unchecksummed_downloads(tmp_path: Path) -> None:
    body = jar_bytes()
    cache = DownloadCache(tmp_path, FakeClient({}, body))  # type: ignore[arg-type]
    md5 = hashlib.md5(body, usedforsecurity=False).hexdigest()
    assert Path(cache.fetch(download_of("md5", md5), None, None)).read_bytes() == body
    with pytest.raises(DownloadFailed):
        cache.fetch(download_of("md5", "0" * 32, "other.jar"), None, None)

    assert Path(cache.fetch(download_of("none", "", "fabric.jar"), None, None)).is_file()
    broken = DownloadCache(tmp_path / "b", FakeClient({}, b"<html>not a jar</html>"))  # type: ignore[arg-type]
    with pytest.raises(DownloadFailed, match="complete JAR"):
        broken.fetch(download_of("none", "", "fabric.jar"), None, None)
    assert not (tmp_path / "b" / ".downloads" / "fabric.jar").exists()


@pytest.mark.parametrize(
    "value", ["/abs/args.txt", "../args.txt", "a/../b.txt", "C:/x.txt", "a\\b.txt", "args.sh", "a//b.txt", ""]
)
def test_unsafe_arguments_files_are_refused(value: str) -> None:
    with pytest.raises(InvalidServerConfiguration):
        ServerConfiguration("s", "s", "s.jar", 1024, launch_arguments_file=value)


def test_the_arguments_file_is_stored_only_when_set(tmp_path: Path) -> None:
    repository = JsonServerConfigurationRepository(tmp_path)
    args = "libraries/net/neoforged/neoforge/26.3.0.119/win_args.txt"
    repository.add(
        ServerConfiguration("neo", "neo", "neoforge-26.3.0.119-installer.jar", 4096, launch_arguments_file=args)
    )
    repository.add(ServerConfiguration("paper", "paper", "paper.jar", 2048))
    saved = json.loads((tmp_path / "server_configurations.json").read_text(encoding="utf-8"))
    assert saved["servers"][0]["launch_arguments_file"] == args
    assert "launch_arguments_file" not in saved["servers"][1]  # still readable by MCServer 2.0
    assert JsonServerConfigurationRepository(tmp_path).get("neo").launch_arguments_file == args


def test_an_arguments_file_replaces_dash_jar(tmp_path: Path) -> None:
    plain = MinecraftProcessConfig("java", ("-Xmx1G",), tmp_path / "s.jar", tmp_path, ("nogui",))
    assert plain.command() == ("java", "-Xmx1G", "-jar", str(tmp_path / "s.jar"), "nogui")
    args = tmp_path / "libraries" / "win_args.txt"
    neo = MinecraftProcessConfig("java", ("-Xmx1G",), tmp_path / "i.jar", tmp_path, ("nogui",), arguments_file=args)
    assert neo.command() == ("java", "-Xmx1G", f"@{args}", "nogui")


class Java:
    def __init__(self) -> None:
        self.asked: list[int | None] = []

    def find(self, minimum_major: int | None = None) -> Any:
        self.asked.append(minimum_major)
        return type("Installation", (), {"executable": "C:/jdk/bin/java.exe"})()


class FakeProcess:
    def __init__(self, command: list[str], cwd: Path, returncode: int, **_kwargs: Any) -> None:
        self.command, self.cwd, self.returncode = command, cwd, returncode
        if returncode == 0:
            folder = Path(cwd) / "libraries" / "net" / "neoforged" / "neoforge" / "26.3.0.119"
            folder.mkdir(parents=True)
            (folder / "win_args.txt").write_text("-p x", encoding="utf-8")

    def poll(self) -> int:
        return self.returncode


def test_the_installer_runs_hidden_and_finds_its_start_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "neo"
    folder.mkdir()
    (folder / "neoforge-26.3.0.119-installer.jar").write_bytes(jar_bytes())
    seen: list[FakeProcess] = []

    def popen(command: list[str], **kwargs: Any) -> FakeProcess:
        process = FakeProcess(command, kwargs["cwd"], 0)
        seen.append(process)
        assert kwargs["creationflags"] == neoforge_installer.NO_CONSOLE_WINDOW
        return process

    monkeypatch.setattr(subprocess, "Popen", popen)
    java = Java()
    installer = NeoForgeInstaller(tmp_path, java)  # type: ignore[arg-type]
    args = installer.install("neo", "neoforge-26.3.0.119-installer.jar", "26.3")
    assert args == "libraries/net/neoforged/neoforge/26.3.0.119/win_args.txt"
    assert seen[0].command[1:] == ["-jar", "neoforge-26.3.0.119-installer.jar", "--installServer"]
    assert java.asked == [25]  # Minecraft 26.x needs Java 25
    assert (folder / ".mcserver" / "install.log").is_file()


def test_a_failed_install_is_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "neo"
    folder.mkdir()
    (folder / "neoforge-1-installer.jar").write_bytes(b"x")
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kwargs: FakeProcess(command, kwargs["cwd"], 1))
    installer = NeoForgeInstaller(tmp_path, Java())  # type: ignore[arg-type]
    with pytest.raises(ServerInstallFailed, match="code 1"):
        installer.install("neo", "neoforge-1-installer.jar", None)
    with pytest.raises(ServerInstallFailed):
        installer.install("neo", "missing-installer.jar", None)
    with pytest.raises(ServerInstallFailed):
        installer.install("..", "neoforge-1-installer.jar", None)
