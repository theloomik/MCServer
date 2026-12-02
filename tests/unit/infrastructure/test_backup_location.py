"""Backups in a folder of the user's choice, integrity checks and the size limit (2.1)."""

from __future__ import annotations

import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mcserver.application.backup_schedule import BackupSchedule, InvalidBackupSchedule
from mcserver.application.backups import BackupFailed, BackupKind
from mcserver.infrastructure.recycle_bin import RecycleBinServerFilesRemover
from mcserver.infrastructure.zip_backup_store import BACKUPS_DIRECTORY, LOCATION_FILE_NAME, ZipBackupStore

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def no_recycle_bin(_path: Path) -> None:
    raise OSError("tests never touch the real Recycle Bin")


@pytest.fixture
def store(tmp_path: Path) -> ZipBackupStore:
    root = tmp_path / "servers"
    server = root / "survival"
    (server / "world").mkdir(parents=True)
    (server / "world" / "level.dat").write_bytes(b"level" * 100)
    (server / "server.properties").write_text("motd=hi\n", encoding="utf-8")
    return ZipBackupStore(
        root,
        RecycleBinServerFilesRemover(root, no_recycle_bin),
        lambda folder: RecycleBinServerFilesRemover(folder, no_recycle_bin),
    )


def create(store: ZipBackupStore, minutes: int = 0, kind: BackupKind = BackupKind.MANUAL):  # type: ignore[no-untyped-def]
    return store.create_backup("survival", "survival", kind, "", False, NOW + timedelta(minutes=minutes), None)


def test_new_backups_go_to_the_chosen_folder_and_old_ones_stay_listed(tmp_path: Path, store: ZipBackupStore) -> None:
    old = create(store)
    chosen = tmp_path / "external drive"
    store.set_backup_location("survival", str(chosen))
    assert store.backup_location("survival") == str(chosen.resolve())

    new = create(store, minutes=1)
    assert (chosen / "survival" / f"{new.backup_id}.zip").is_file()
    assert [info.backup_id for info in store.list_backups("survival")] == [new.backup_id, old.backup_id]

    store.verify_backup("survival", new.backup_id)
    removed = store.delete_backup("survival", new.backup_id)
    assert removed.kind == "trash" and not (chosen / "survival" / f"{new.backup_id}.zip").exists()
    assert (chosen / "survival" / ".trash").is_dir()  # moved aside, never deleted

    store.set_backup_location("survival", None)
    assert store.backup_location("survival") is None
    assert [info.backup_id for info in store.list_backups("survival")] == [old.backup_id]


def test_folders_inside_the_servers_folder_or_relative_are_refused(tmp_path: Path, store: ZipBackupStore) -> None:
    for folder in (str(tmp_path / "servers"), str(tmp_path / "servers" / "survival" / "b"), "relative/folder"):
        with pytest.raises(BackupFailed):
            store.set_backup_location("survival", folder)
    assert store.backup_location("survival") is None


def test_an_unreadable_location_file_means_the_default(tmp_path: Path, store: ZipBackupStore) -> None:
    folder = tmp_path / "servers" / BACKUPS_DIRECTORY / "survival"
    folder.mkdir(parents=True)
    (folder / LOCATION_FILE_NAME).write_text("{broken", encoding="utf-8")
    assert store.backup_location("survival") is None
    info = create(store)
    assert (folder / f"{info.backup_id}.zip").is_file()


def test_a_damaged_archive_is_reported(tmp_path: Path, store: ZipBackupStore) -> None:
    info = create(store)
    archive = tmp_path / "servers" / BACKUPS_DIRECTORY / "survival" / f"{info.backup_id}.zip"
    with zipfile.ZipFile(archive) as zip_file:
        member = zip_file.getinfo("world/level.dat")
    data = bytearray(archive.read_bytes())
    offset = member.header_offset
    name_length = int.from_bytes(data[offset + 26 : offset + 28], "little")
    extra_length = int.from_bytes(data[offset + 28 : offset + 30], "little")
    start = offset + 30 + name_length + extra_length  # the first byte of the compressed data
    data[start + member.compress_size // 2] ^= 0xFF
    archive.write_bytes(bytes(data))
    with pytest.raises(BackupFailed, match="damaged"):
        store.verify_backup("survival", info.backup_id)

    archive.write_bytes(b"not a zip")
    with pytest.raises(BackupFailed, match="damaged"):
        store.verify_backup("survival", info.backup_id)


def test_a_new_archive_that_does_not_read_back_is_not_kept(
    tmp_path: Path, store: ZipBackupStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mcserver.infrastructure.zip_backup_store._first_damaged", lambda _archive: "world/level.dat")
    with pytest.raises(BackupFailed, match="read back"):
        create(store)
    assert list((tmp_path / "servers" / BACKUPS_DIRECTORY / "survival").glob("*.zip*")) == []


def test_the_size_limit_is_stored_and_validated(store: ZipBackupStore) -> None:
    store.save_schedule("survival", BackupSchedule(True, 6, 10, 25))
    assert store.load_schedule("survival").max_total_gb == 25
    with pytest.raises(InvalidBackupSchedule):
        BackupSchedule(True, 6, 10, -1)


def test_backups_made_in_the_same_second_in_two_folders_get_different_ids(
    tmp_path: Path, store: ZipBackupStore
) -> None:
    first = create(store)
    store.set_backup_location("survival", str(tmp_path / "other"))
    second = create(store)  # same time stamp, other folder
    assert first.backup_id != second.backup_id
    assert len(store.list_backups("survival")) == 2
