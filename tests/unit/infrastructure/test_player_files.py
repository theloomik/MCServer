"""The server's player list files, the session log, and the Mojang lookup (no real requests)."""

from __future__ import annotations

import io
import json
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from mcserver.application.player_stats import SessionEvent, SessionEventKind
from mcserver.application.players import PlayerLookupUnavailable
from mcserver.domain.players import PlayerList, PlayerRecord
from mcserver.infrastructure import player_files
from mcserver.infrastructure.mojang_profiles import MojangProfiles
from mcserver.infrastructure.player_files import FilePlayerListStore, FileSessionLog
from mcserver.infrastructure.server_data import ServerFolders


class Repository:
    def __init__(self, directory: str = "survival") -> None:
        self.directory = directory

    def get(self, _server_id: str) -> Any:
        return type("Configuration", (), {"directory": self.directory})()


@pytest.fixture
def folders(tmp_path: Path) -> ServerFolders:
    (tmp_path / "survival").mkdir()
    return ServerFolders(tmp_path, Repository())  # type: ignore[arg-type]


def test_lists_round_trip_and_keep_fields_mcserver_does_not_edit(tmp_path: Path, folders: ServerFolders) -> None:
    ops = [
        {
            "uuid": "069a79f444e94726a5befca90e38aaf5",
            "name": "Notch",
            "level": 2,
            "bypassesPlayerLimit": True,
            "pluginField": 7,
        },
        {"uuid": "not-a-uuid", "name": "Broken"},
        "junk",
    ]
    (tmp_path / "survival" / "ops.json").write_text(json.dumps(ops), encoding="utf-8")
    store = FilePlayerListStore(folders)

    (record,) = store.load("survival", PlayerList.OPERATORS)
    assert record.uuid == "069a79f4-44e9-4726-a5be-fca90e38aaf5" and record.level == 2
    store.save(
        "survival", PlayerList.OPERATORS, (record, PlayerRecord("Alex", "00000000-0000-3000-8000-000000000001", 4))
    )

    saved = json.loads((tmp_path / "survival" / "ops.json").read_text(encoding="utf-8"))
    assert saved[0] == {
        "uuid": "069a79f4-44e9-4726-a5be-fca90e38aaf5",
        "name": "Notch",
        "level": 2,
        "bypassesPlayerLimit": True,
        "pluginField": 7,
    }
    assert saved[1]["level"] == 4


def test_missing_empty_and_damaged_lists_read_as_empty(tmp_path: Path, folders: ServerFolders) -> None:
    store = FilePlayerListStore(folders)
    assert store.load("survival", PlayerList.WHITELIST) == ()
    (tmp_path / "survival" / "whitelist.json").write_text("", encoding="utf-8")
    assert store.load("survival", PlayerList.WHITELIST) == ()
    (tmp_path / "survival" / "whitelist.json").write_text("{broken", encoding="utf-8")
    assert store.load("survival", PlayerList.WHITELIST) == ()


def test_ban_entries_have_the_server_format(tmp_path: Path, folders: ServerFolders) -> None:
    store = FilePlayerListStore(folders)
    ban = PlayerRecord("Griefer", "00000000-0000-3000-8000-000000000002", reason="spawn", extra={"expires": "forever"})
    store.save("survival", PlayerList.BANNED, (ban,))
    (entry,) = json.loads((tmp_path / "survival" / "banned-players.json").read_text(encoding="utf-8"))
    assert entry == {
        "uuid": "00000000-0000-3000-8000-000000000002",
        "name": "Griefer",
        "expires": "forever",
        "reason": "spawn",
    }


def test_folders_outside_the_root_are_refused(tmp_path: Path) -> None:
    with pytest.raises(LookupError):
        ServerFolders(tmp_path, Repository("../elsewhere")).folder("survival")  # type: ignore[arg-type]


def test_session_log_appends_reads_and_rotates(
    tmp_path: Path, folders: ServerFolders, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = FileSessionLog(folders)
    first = SessionEvent(datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc), SessionEventKind.JOIN, "Steve")
    log.append("survival", first)
    data = tmp_path / "survival" / ".mcserver"
    with (data / "sessions.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("not json\n")
    monkeypatch.setattr(player_files, "MAX_SESSION_LOG_BYTES", 10)
    second = SessionEvent(datetime(2026, 12, 1, 19, 0, tzinfo=timezone.utc), SessionEventKind.STOP)
    log.append("survival", second)

    assert (data / "sessions.1.jsonl").is_file()
    assert log.read("survival") == (first, second)


class FakeOpener:
    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.urls: list[str] = []

    def open(self, request: Any, timeout: float) -> Any:
        self.urls.append(request.full_url)
        if isinstance(self.answer, Exception):
            raise self.answer
        body = io.BytesIO(json.dumps(self.answer).encode() if self.answer is not None else b"")
        body.status = 200 if self.answer is not None else 204  # type: ignore[attr-defined]
        return body


def profiles(answer: Any) -> tuple[MojangProfiles, FakeOpener]:
    lookup = MojangProfiles()
    opener = FakeOpener(answer)
    lookup._opener = opener  # type: ignore[assignment]
    return lookup, opener


def test_mojang_lookup_reads_the_id_and_spelling() -> None:
    lookup, opener = profiles({"id": "069a79f444e94726a5befca90e38aaf5", "name": "Notch"})
    assert lookup.uuid_for("notch") == ("069a79f4-44e9-4726-a5be-fca90e38aaf5", "Notch")
    assert opener.urls == ["https://api.mojang.com/users/profiles/minecraft/notch"]


def test_unknown_players_and_failures() -> None:
    assert profiles(None)[0].uuid_for("Nobody") is None
    not_found = urllib.error.HTTPError("u", 404, "Not Found", {}, None)  # type: ignore[arg-type]
    assert profiles(not_found)[0].uuid_for("Nobody") is None
    bedrock, opener = profiles({"id": "x"})
    assert bedrock.uuid_for(".BedrockGuy") is None and opener.urls == []
    for failure in (urllib.error.URLError("offline"), {"name": "no id"}):
        with pytest.raises(PlayerLookupUnavailable):
            profiles(failure)[0].uuid_for("Steve")
