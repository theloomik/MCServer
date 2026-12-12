"""MCServer's own updates (GitHub releases) and the start-with-Windows entry (no real requests or registry)."""

from __future__ import annotations

import hashlib
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from mcserver.application.app_updates import AppRelease, AppUpdates, AppUpdateUnavailable, parse_version
from mcserver.infrastructure import github_releases
from mcserver.infrastructure.github_releases import LATEST_RELEASE, GitHubReleases, release_from
from mcserver.infrastructure.windows_startup import RUN_KEY, VALUE_NAME, WindowsLaunchAtLogin

INSTALLER = b"MZ installer bytes"
SHA = hashlib.sha256(INSTALLER).hexdigest()
URL = "https://github.com/theloomik/MCServer/releases/download/2.1.0/MCServer-2.1.0-setup.exe"
ANSWER = {
    "tag_name": "2.1.0",
    "html_url": "https://github.com/theloomik/MCServer/releases/tag/2.1.0",
    "assets": [
        {"name": "notes.txt", "browser_download_url": "x"},
        {
            "name": "MCServer-2.1.0-setup.exe",
            "browser_download_url": URL,
            "size": len(INSTALLER),
            "digest": f"sha256:{SHA}",
        },
    ],
}


def test_versions_are_compared_by_number() -> None:
    assert parse_version("2.10.0") == (2, 10, 0) and parse_version("v2.1.3") == (2, 1, 3)
    assert parse_version("2.1") is None and parse_version("2.1.0-beta") is None
    assert parse_version("2.10.0") > parse_version("2.9.9")  # type: ignore[operator]


def test_the_github_answer_is_read() -> None:
    release = release_from(ANSWER)
    assert release == AppRelease("2.1.0", ANSWER["html_url"], "MCServer-2.1.0-setup.exe", URL, len(INSTALLER), SHA)
    assert release.installable
    without_digest = json.loads(json.dumps(ANSWER))
    del without_digest["assets"][1]["digest"]
    assert not release_from(without_digest).installable
    assert release_from({"tag_name": "v2.2.0", "assets": []}) == AppRelease("2.2.0", "")
    with pytest.raises(AppUpdateUnavailable):
        release_from({"no": "tag"})


class Settings:
    def __init__(self, **values: Any) -> None:
        self.current = type("Current", (), {"check_for_updates": True, "last_update_check": None, **values})()
        self.updated: list[dict[str, Any]] = []

    def update(self, **changes: Any) -> None:
        self.updated.append(changes)
        for name, value in changes.items():
            setattr(self.current, name, value)


class Source:
    def __init__(self, release: AppRelease) -> None:
        self.release = release
        self.downloads = 0

    def latest(self) -> AppRelease:
        return self.release

    def download(self, release: AppRelease, progress: Any, cancel: Any) -> str:
        self.downloads += 1
        return "C:/updates/MCServer-2.1.0-setup.exe"


NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def test_the_daily_check_and_what_counts_as_newer() -> None:
    settings = Settings()
    updates = AppUpdates(Source(release_from(ANSWER)), "2.0.0", settings, clock=lambda: NOW)  # type: ignore[arg-type]
    assert updates.due()
    found = updates.check()
    assert found is not None and found.version == "2.1.0"
    assert settings.updated == [{"last_update_check": NOW.isoformat(timespec="seconds")}]
    assert not updates.due()
    later = AppUpdates(Source(found), "2.0.0", settings, clock=lambda: NOW + timedelta(hours=25))  # type: ignore[arg-type]
    assert later.due()
    assert AppUpdates(Source(found), "2.1.0", Settings(), clock=lambda: NOW).check() is None  # type: ignore[arg-type]
    assert not AppUpdates(Source(found), "2.0.0", Settings(check_for_updates=False)).due()  # type: ignore[arg-type]


def test_only_a_verifiable_installer_is_downloaded() -> None:
    source = Source(AppRelease("2.1.0", "page"))
    updates = AppUpdates(source, "2.0.0", Settings())  # type: ignore[arg-type]
    with pytest.raises(AppUpdateUnavailable):
        updates.download(AppRelease("2.1.0", "page"))
    assert updates.download(release_from(ANSWER)).endswith("setup.exe") and source.downloads == 1


class FakeOpener:
    def __init__(self, bodies: dict[str, Any]) -> None:
        self.bodies = bodies

    def open(self, request: Any, timeout: float) -> io.BytesIO:
        body = self.bodies[request.full_url]
        if isinstance(body, Exception):
            raise body
        return io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())


def source_with(tmp_path: Path, bodies: dict[str, Any]) -> GitHubReleases:
    releases = GitHubReleases(tmp_path / "updates")
    releases._opener = FakeOpener(bodies)  # type: ignore[assignment]
    return releases


def test_the_installer_is_kept_only_when_it_matches(tmp_path: Path) -> None:
    good = source_with(tmp_path, {LATEST_RELEASE: ANSWER, URL: INSTALLER})
    release = good.latest()
    path = Path(good.download(release, None, None))
    assert path.read_bytes() == INSTALLER and path.name == "MCServer-2.1.0-setup.exe"

    tampered = source_with(tmp_path / "b", {URL: b"MZ something else"})
    with pytest.raises(AppUpdateUnavailable):
        tampered.download(release, None, None)
    assert list((tmp_path / "b" / "updates").glob("*")) == []


def test_only_github_hosts_are_contacted() -> None:
    with pytest.raises(AppUpdateUnavailable):
        github_releases._checked("https://example.com/MCServer-2.1.0-setup.exe")
    with pytest.raises(AppUpdateUnavailable):
        github_releases._checked("http://github.com/x")
    assert github_releases._checked(URL) == URL


class FakeKey:
    def __enter__(self) -> FakeKey:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.keys: list[str] = []

    def OpenKey(self, root: str, key: str) -> FakeKey:  # noqa: N802 (winreg API)
        self.keys.append(key)
        return FakeKey()

    def CreateKeyEx(self, root: str, key: str, reserved: int, access: int) -> FakeKey:  # noqa: N802
        self.keys.append(key)
        return FakeKey()

    def QueryValueEx(self, key: FakeKey, name: str) -> tuple[str, int]:  # noqa: N802
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], 1

    def SetValueEx(self, key: FakeKey, name: str, reserved: int, kind: int, value: str) -> None:  # noqa: N802
        self.values[name] = value

    def DeleteValue(self, key: FakeKey, name: str) -> None:  # noqa: N802
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


@pytest.mark.skipif(sys.platform != "win32", reason="the Run key exists on Windows only")
def test_start_with_windows_writes_and_removes_the_run_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeWinreg()
    monkeypatch.setitem(sys.modules, "winreg", fake)
    entry = WindowsLaunchAtLogin(Path(r"C:\Program Files\MCServer\MCServer.exe"))
    assert entry.available and not entry.enabled()
    entry.set_enabled(True)
    assert fake.values[VALUE_NAME] == '"C:\\Program Files\\MCServer\\MCServer.exe" --minimized'
    assert entry.enabled() and fake.keys[-1] == RUN_KEY
    entry.set_enabled(False)
    entry.set_enabled(False)  # already gone: fine
    assert not entry.enabled()


def test_a_copy_run_from_source_cannot_start_with_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    entry = WindowsLaunchAtLogin()
    assert not entry.available and not entry.enabled()
    with pytest.raises(OSError):
        entry.set_enabled(True)


def test_old_installers_are_removed_but_nothing_else(tmp_path: Path) -> None:
    folder = tmp_path / "updates"
    folder.mkdir()
    for name in ("MCServer-2.1.1-setup.exe", "MCServer-2.1.2-setup.exe", "MCServer-2.1.3-setup.exe.partial"):
        (folder / name).write_bytes(b"x")
    keep = [folder / "notes.txt", folder / "other-setup.exe", folder / "MCServer-2.1.0-setup.exe.bak"]
    for path in keep:
        path.write_bytes(b"x")
    (folder / "MCServer-9-setup.exe").mkdir()  # a folder with that name is not ours to delete

    assert GitHubReleases(folder).remove_old_installers() == 3
    assert sorted(path.name for path in folder.iterdir()) == sorted(
        [*(path.name for path in keep), "MCServer-9-setup.exe"]
    )


def test_no_updates_folder_yet_is_fine(tmp_path: Path) -> None:
    assert GitHubReleases(tmp_path / "missing").remove_old_installers() == 0
