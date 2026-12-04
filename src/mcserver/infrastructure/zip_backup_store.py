"""Zip archives of server folders with JSON metadata (M3-BE-03, ADR 0008).

Layout: ``<servers root>/.backups/<server_id>/<backup_id>.zip`` plus
``<backup_id>.json``.

* **What is archived:** the whole server folder except files the server can
  recreate or that MCServer owns: ``cache``, ``libraries``, ``versions``,
  ``logs``, ``crash-reports``, ``debug``, ``.mcserver`` and every
  ``session.lock``.
* **Create:** checks free disk space, writes ``<id>.zip.partial`` and renames
  it when complete; a failure removes only that partial file.
* **Restore:** extracts into a staging folder (rejecting paths that escape it,
  verifying every file's CRC), then swaps: the current folder is renamed aside,
  the staging folder takes its place, the excluded items (logs, libraries…) are
  moved back in, and the replaced folder goes to the Recycle Bin. Until the swap
  the original folder is untouched; a crash in between is repaired by
  ``recover_interrupted_restores``.
* **Delete:** archives go to the Recycle Bin (or the trash folder), like server
  folders. Server files are never deleted permanently.
* **Another folder (2.1):** a server's new backups can go to a folder of the
  user's choice (``<folder>/<server_id>``, for example on another drive), kept
  in ``location.json``. Backups already in the default folder stay listed.
* **Integrity (2.1):** every new archive is read back and its CRCs checked
  before it counts as made; ``verify_backup`` repeats that check on demand.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import zipfile
import zlib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path, PurePosixPath

from mcserver.application.backup_schedule import BackupSchedule, InvalidBackupSchedule
from mcserver.application.backups import BackupFailed, BackupInfo, BackupKind, BackupProgress
from mcserver.application.ports import RemovedServerFiles
from mcserver.domain.server_configuration import is_safe_name
from mcserver.infrastructure.recycle_bin import RecycleBinServerFilesRemover

SCHEDULE_FILE_NAME = "schedule.json"
LOCATION_FILE_NAME = "location.json"
_METADATA_FILES = frozenset({SCHEDULE_FILE_NAME, LOCATION_FILE_NAME})

BACKUPS_DIRECTORY = ".backups"
EXCLUDED_TOP_LEVEL = frozenset({"cache", "libraries", "versions", "logs", "crash-reports", "debug", ".mcserver"})
EXCLUDED_NAMES = frozenset({"session.lock"})
_STAGING_PREFIX = ".restore-"
_OLD_PREFIX = ".restore-old-"
_CHUNK = 1024 * 1024
_FREE_SPACE_MARGIN = 64 * 1024 * 1024

_logger = logging.getLogger(__name__)


class ZipBackupStore:
    """Implement ``BackupStore`` inside one servers root."""

    def __init__(
        self,
        servers_directory: Path,
        remover: RecycleBinServerFilesRemover | None = None,
        remover_for: Callable[[Path], RecycleBinServerFilesRemover] | None = None,
    ) -> None:
        """Keep archives under ``<servers_directory>/.backups`` (or a folder chosen per server).

        ``remover_for`` returns the remover for a chosen folder outside the servers root.
        """
        self._root = servers_directory.resolve()
        self._remover = remover or RecycleBinServerFilesRemover(self._root)
        self._remover_for = remover_for or RecycleBinServerFilesRemover

    # --- listing -------------------------------------------------------------------------------

    def list_backups(self, server_id: str) -> tuple[BackupInfo, ...]:
        """Return backups with readable metadata whose archive exists, newest first."""
        found: list[BackupInfo] = []
        seen: set[str] = set()
        for folder in self._folders(server_id):
            for metadata in folder.glob("*.json") if folder.is_dir() else ():
                if metadata.name in _METADATA_FILES:
                    continue
                try:
                    info = _info_from(json.loads(metadata.read_text(encoding="utf-8")))
                except (OSError, ValueError, KeyError, TypeError):
                    _logger.warning("Ignoring unreadable backup metadata %s.", metadata)
                    continue
                if info.server_id != server_id or info.backup_id in seen:
                    continue
                if (folder / f"{info.backup_id}.zip").is_file():
                    seen.add(info.backup_id)
                    found.append(info)
        return tuple(sorted(found, key=lambda info: (info.created_at, info.backup_id), reverse=True))

    # --- create --------------------------------------------------------------------------------

    def create_backup(
        self,
        server_id: str,
        directory: str,
        kind: BackupKind,
        note: str,
        online: bool,
        created_at: datetime,
        progress: BackupProgress | None,
    ) -> BackupInfo:
        """Archive the server folder; on any failure nothing is left behind."""
        source = self._server_folder(directory)
        if not source.is_dir():
            raise BackupFailed(server_id, "the server folder does not exist")
        files = list(_backup_files(source))
        total = sum(size for _path, _name, size in files)
        folder = self._primary_folder(server_id)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise BackupFailed(server_id, f"the backup folder {folder} cannot be used: {error}") from error
        free = shutil.disk_usage(folder).free
        if free < total + _FREE_SPACE_MARGIN:
            raise BackupFailed(
                server_id, f"not enough free disk space ({free // 2**20} MB free, about {total // 2**20} MB needed)"
            )
        backup_id = self._new_id(self._folders(server_id), created_at, kind)
        partial = folder / f"{backup_id}.zip.partial"
        archive = folder / f"{backup_id}.zip"
        done = 0
        try:
            with zipfile.ZipFile(partial, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zip_file:
                for path, name, _size in files:
                    try:
                        with (
                            path.open("rb") as reader,
                            zip_file.open(_zip_info(path, name), "w", force_zip64=True) as writer,
                        ):
                            while chunk := reader.read(_CHUNK):
                                writer.write(chunk)
                                done += len(chunk)
                                if progress is not None:
                                    progress(done, total)
                    except FileNotFoundError:
                        continue  # removed while archiving (temporary files)
            damaged = _first_damaged(partial)
            if damaged is not None:
                raise BackupFailed(server_id, f"the new archive did not read back correctly ({damaged})")
            os.replace(partial, archive)
        except BackupFailed:
            partial.unlink(missing_ok=True)
            raise
        except (OSError, zipfile.BadZipFile) as error:
            partial.unlink(missing_ok=True)
            raise BackupFailed(server_id, f"the archive could not be written: {error}") from error
        except BaseException:
            partial.unlink(missing_ok=True)  # cancelled: no half-written archive is kept
            raise
        info = BackupInfo(
            backup_id, server_id, created_at.isoformat(timespec="seconds"), archive.stat().st_size, kind, note, online
        )
        try:
            _write_json(folder / f"{backup_id}.json", _info_to(info, directory))
        except OSError as error:
            archive.unlink(missing_ok=True)
            raise BackupFailed(server_id, f"the backup description could not be written: {error}") from error
        return info

    # --- restore -------------------------------------------------------------------------------

    def restore_backup(self, server_id: str, directory: str, backup_id: str, progress: BackupProgress | None) -> None:
        """Replace the server folder with the archive (see the module docstring for the safety steps)."""
        archive = self._archive(server_id, backup_id)
        target = self._server_folder(directory)
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        staging = self._root / f"{_STAGING_PREFIX}{directory}-{stamp}"
        try:
            staging.mkdir()
            _extract(archive, staging, progress)
        except (OSError, zipfile.BadZipFile, ValueError, zlib.error) as error:
            shutil.rmtree(staging, ignore_errors=True)  # only the copy extracted by this call
            raise BackupFailed(server_id, f"the backup could not be read: {error}") from error
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)  # cancelled before the swap: the server folder is untouched
            raise
        old = self._root / f"{_OLD_PREFIX}{directory}-{stamp}"
        try:
            if target.exists():
                os.replace(target, old)
            os.replace(staging, target)
        except OSError as error:
            if old.exists() and not target.exists():
                os.replace(old, target)
            shutil.rmtree(staging, ignore_errors=True)
            raise BackupFailed(server_id, f"the server folder could not be replaced: {error}") from error
        self._finish_swap(old, target)

    def _finish_swap(self, old: Path, target: Path) -> None:
        """Move the excluded items back from the replaced folder, then recycle what remains of it."""
        if not old.exists():
            return
        for name in EXCLUDED_TOP_LEVEL:
            if (old / name).exists() and not (target / name).exists():
                try:
                    os.replace(old / name, target / name)
                except OSError:
                    _logger.warning("Could not move %s back after a restore.", old / name)
        try:
            self._remover.remove_path(old)
        except Exception:
            _logger.warning("The replaced folder %s was kept; delete it manually when no longer needed.", old)

    def recover_interrupted_restores(self) -> tuple[str, ...]:
        """Put back an original folder a crash left aside, finish half-done swaps, drop staging copies."""
        repaired: list[str] = []
        if not self._root.is_dir():
            return ()
        for old in sorted(self._root.glob(f"{_OLD_PREFIX}*")):
            directory = old.name[len(_OLD_PREFIX) :].rsplit("-", 1)[0]
            if not is_safe_name(directory):
                continue
            target = self._root / directory
            if not target.exists():
                os.replace(old, target)  # the swap never happened: the original comes back
            else:
                self._finish_swap(old, target)  # the swap happened: finish it
            repaired.append(directory)
        for staging in self._root.glob(f"{_STAGING_PREFIX}*"):
            if not staging.name.startswith(_OLD_PREFIX):
                shutil.rmtree(staging, ignore_errors=True)  # an extracted copy that was never swapped in
        return tuple(repaired)

    # --- schedule ------------------------------------------------------------------------------

    def load_schedule(self, server_id: str) -> BackupSchedule:
        """Return the stored schedule; a missing or damaged file means \"off\" (logged)."""
        path = self._backup_folder(server_id) / SCHEDULE_FILE_NAME
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return BackupSchedule(
                enabled=data["enabled"],
                interval_hours=data["interval_hours"],
                keep=data["keep"],
                max_total_gb=data.get("max_total_gb", 0),
            )
        except FileNotFoundError:
            return BackupSchedule()
        except (OSError, ValueError, KeyError, TypeError, InvalidBackupSchedule):
            _logger.warning("Ignoring the unreadable backup schedule %s.", path)
            return BackupSchedule()

    def save_schedule(self, server_id: str, schedule: BackupSchedule) -> None:
        """Store ``schedule`` next to the server's backups."""
        folder = self._backup_folder(server_id)
        data: dict[str, object] = {
            "format_version": 1,
            "enabled": schedule.enabled,
            "interval_hours": schedule.interval_hours,
            "keep": schedule.keep,
            "max_total_gb": schedule.max_total_gb,
        }
        try:
            folder.mkdir(parents=True, exist_ok=True)
            _write_json(folder / SCHEDULE_FILE_NAME, data)
        except OSError as error:
            raise BackupFailed(server_id, f"the backup schedule could not be saved: {error}") from error

    # --- delete --------------------------------------------------------------------------------

    def delete_backup(self, server_id: str, backup_id: str) -> RemovedServerFiles:
        """Move the archive and its description to the Recycle Bin (or trash)."""
        archive = self._archive(server_id, backup_id)
        inside_root = self._root in archive.resolve().parents
        remover = self._remover if inside_root else self._remover_for(archive.parent)
        result = remover.remove_path(archive)
        metadata = archive.with_suffix(".json")
        if metadata.exists():
            remover.remove_path(metadata)
        return result

    # --- integrity -----------------------------------------------------------------------------

    def verify_backup(self, server_id: str, backup_id: str) -> None:
        """Read the whole archive and check every file's CRC; raise ``BackupFailed`` if it is damaged."""
        archive = self._archive(server_id, backup_id)
        damaged = _first_damaged(archive)
        if damaged is not None:
            raise BackupFailed(server_id, f"the backup {backup_id} is damaged ({damaged})")

    # --- location ------------------------------------------------------------------------------

    def backup_location(self, server_id: str) -> str | None:
        """Return the folder chosen for new backups (``None``: the default inside the servers folder)."""
        path = self._backup_folder(server_id) / LOCATION_FILE_NAME
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            _logger.warning("Ignoring the unreadable backup location %s.", path)
            return None
        folder = data.get("folder") if isinstance(data, dict) else None
        return folder if isinstance(folder, str) and folder else None

    def set_backup_location(self, server_id: str, folder: str | None) -> None:
        """Put new backups into ``folder`` (``None``: back to the default); the folder must be usable."""
        if folder is not None:
            chosen = Path(folder)
            if not chosen.is_absolute():
                raise BackupFailed(server_id, "choose a complete folder path")
            resolved = chosen.resolve()
            if resolved == self._root or self._root in resolved.parents:
                raise BackupFailed(server_id, "choose a folder outside the servers folder")
            target = resolved / server_id
            try:
                target.mkdir(parents=True, exist_ok=True)
                probe = target / ".mcserver-write-test"
                probe.write_bytes(b"")
                probe.unlink()
            except OSError as error:
                raise BackupFailed(server_id, f"cannot write to {resolved}: {error}") from error
            folder = str(resolved)
        default = self._backup_folder(server_id)
        try:
            default.mkdir(parents=True, exist_ok=True)
            _write_json(default / LOCATION_FILE_NAME, {"format_version": 1, "folder": folder})
        except OSError as error:
            raise BackupFailed(server_id, f"the backup folder could not be saved: {error}") from error

    # --- helpers -------------------------------------------------------------------------------

    def _backup_folder(self, server_id: str) -> Path:
        if not is_safe_name(server_id):
            raise BackupFailed(server_id, "invalid server identifier")
        return self._root / BACKUPS_DIRECTORY / server_id

    def _primary_folder(self, server_id: str) -> Path:
        """Return where new backups of ``server_id`` go."""
        chosen = self.backup_location(server_id)
        return Path(chosen) / server_id if chosen else self._backup_folder(server_id)

    def _folders(self, server_id: str) -> list[Path]:
        """Return the chosen folder (if any) and the default one."""
        folders = [self._primary_folder(server_id)]
        default = self._backup_folder(server_id)
        if default not in folders:
            folders.append(default)
        return folders

    def _server_folder(self, directory: str) -> Path:
        if not is_safe_name(directory):
            raise BackupFailed(directory, "invalid server folder name")
        return self._root / directory

    def _archive(self, server_id: str, backup_id: str) -> Path:
        if not is_safe_name(backup_id):
            raise BackupFailed(server_id, "invalid backup identifier")
        for folder in self._folders(server_id):
            archive = folder / f"{backup_id}.zip"
            if archive.is_file():
                return archive
        raise BackupFailed(server_id, f"the archive {backup_id}.zip is missing")

    @staticmethod
    def _new_id(folders: list[Path], created_at: datetime, kind: BackupKind) -> str:
        """Return an identifier no backup of this server uses, in any of its folders."""
        base = f"{created_at.strftime('%Y%m%d-%H%M%S')}-{kind.value}"
        candidate, number = base, 2
        while any(
            (folder / f"{candidate}.zip").exists() or (folder / f"{candidate}.json").exists() for folder in folders
        ):
            candidate, number = f"{base}-{number}", number + 1
        return candidate


def _first_damaged(archive: Path) -> str | None:
    """Return the first damaged member of ``archive`` (or why it cannot be read), ``None`` when all is well."""
    try:
        with zipfile.ZipFile(archive) as zip_file:
            return zip_file.testzip()
    except (OSError, zipfile.BadZipFile, zlib.error, ValueError) as error:
        return str(error) or type(error).__name__


def _backup_files(source: Path):  # type: ignore[no-untyped-def]
    """Yield (path, archive name, size) of every file to archive, sorted, skipping exclusions and links."""
    for base, folders, names in os.walk(source, followlinks=False):
        relative = Path(base).relative_to(source)
        if relative == Path("."):
            folders[:] = [name for name in folders if name not in EXCLUDED_TOP_LEVEL]
        folders.sort()
        for name in sorted(names):
            path = Path(base) / name
            if name in EXCLUDED_NAMES or path.is_symlink() or (relative == Path(".") and name in EXCLUDED_TOP_LEVEL):
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            yield path, (relative / name).as_posix(), size


def _zip_info(path: Path, name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo.from_file(path, name)
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def _extract(archive: Path, staging: Path, progress: BackupProgress | None) -> None:
    """Extract every member into ``staging``; refuse names that would escape it."""
    with zipfile.ZipFile(archive) as zip_file:
        members = zip_file.infolist()
        total = sum(member.file_size for member in members)
        done = 0
        for member in members:
            name = PurePosixPath(member.filename)
            if name.is_absolute() or ".." in name.parts or ":" in member.filename:
                raise ValueError(f"unsafe path in archive: {member.filename}")
            destination = staging.joinpath(*name.parts)
            if member.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with zip_file.open(member) as reader, destination.open("xb") as writer:  # CRC is checked on read
                while chunk := reader.read(_CHUNK):
                    writer.write(chunk)
                    done += len(chunk)
                    if progress is not None:
                        progress(done, total)


def _write_json(path: Path, data: dict[str, object]) -> None:
    temporary = path.with_suffix(".json.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _info_to(info: BackupInfo, directory: str) -> dict[str, object]:
    return {
        "format_version": 1,
        "backup_id": info.backup_id,
        "server_id": info.server_id,
        "directory": directory,
        "created_at": info.created_at,
        "size_bytes": info.size_bytes,
        "kind": info.kind.value,
        "note": info.note,
        "online": info.online,
    }


def _info_from(data: dict[str, object]) -> BackupInfo:
    if data.get("format_version") != 1:
        raise ValueError("unsupported backup metadata version")
    size = data["size_bytes"]
    if not isinstance(size, int):
        raise TypeError("size_bytes")
    return BackupInfo(
        backup_id=str(data["backup_id"]),
        server_id=str(data["server_id"]),
        created_at=str(data["created_at"]),
        size_bytes=size,
        kind=BackupKind(str(data["kind"])),
        note=str(data.get("note", "")),
        online=bool(data.get("online", False)),
    )
