"""Turn backend exceptions into user-facing messages; independent of Qt."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from mcserver.application.app_updates import AppUpdateUnavailable
from mcserver.application.backup_schedule import INTERVAL_HOURS_RANGE, KEEP_RANGE, InvalidBackupSchedule
from mcserver.application.backups import BackupFailed, BackupNotFound, BackupNotPossible
from mcserver.application.discord import DiscordUnavailable, InvalidWebhook
from mcserver.application.errors import (
    ActiveServerAlreadyExists,
    EulaNotAccepted,
    InvalidJavaExecutable,
    InvalidServerCommand,
    InvalidSourceJar,
    JavaNotFound,
    JavaVersionTooOld,
    ProcessGuardUnavailable,
    ProvisioningRollbackFailed,
    ServerCommandFailed,
    ServerConfigurationAlreadyExists,
    ServerConfigurationNotFound,
    ServerConfigurationStorageError,
    ServerCreationRollbackFailed,
    ServerDirectoryAlreadyExists,
    ServerDirectoryInUse,
    ServerFilesRemovalFailed,
    ServerIsRunning,
    ServerJarAlreadyExists,
    ServerNotRunning,
    ServerPortInUse,
    ServerProvisioningError,
    ServerStartFailed,
    ServerStopFailed,
    ServerStopTimedOut,
    ServerWorldInUse,
)
from mcserver.application.players import PlayerListsBusy, PlayerLookupUnavailable, PlayerNotFound
from mcserver.application.progress import OperationCancelled
from mcserver.application.public_access import InternetCheckUnavailable, PortMappingError
from mcserver.application.server_catalog import CatalogUnavailable, DownloadFailed
from mcserver.application.server_coordinator import FailureKind, ServerFailure
from mcserver.application.server_installers import ServerInstallFailed
from mcserver.application.server_text_files import ConfigChangedOnDisk, UnsupportedTextFile
from mcserver.application.settings import InvalidSettings
from mcserver.application.worlds import (
    InvalidWorldName,
    InvalidWorldSource,
    WorldAlreadyExists,
    WorldIsActive,
    WorldNotFound,
)
from mcserver.domain.diagnostics import FailureHint
from mcserver.domain.errors import InvalidServerConfiguration
from mcserver.domain.players import InvalidPlayerName
from mcserver.domain.scheduled_tasks import InvalidTask
from mcserver.domain.server_properties import InvalidServerProperties
from mcserver.presentation.i18n.catalog import Messages


@dataclass(frozen=True, slots=True)
class UserMessage:
    """A message key with parameters for the catalog, plus untranslated technical details."""

    key: str
    params: Mapping[str, object] = field(default_factory=dict)
    details: str = ""


def render_message(messages: Messages, message: UserMessage) -> str:
    """Render ``message``; a parameter named ``<name>_key`` is translated and passed as ``<name>``."""
    params: dict[str, object] = {}
    nested: dict[str, object] = {}
    for name, value in message.params.items():
        if name.endswith("_key") and isinstance(value, str):
            nested[name[: -len("_key")]] = value
        else:
            params[name] = value
    for name, key in nested.items():
        params[name] = messages.text(str(key), **params)
    return messages.text(message.key, **params)


def describe_error(error: BaseException) -> UserMessage:
    """Map an exception to a message; unknown errors get a generic message with details."""
    details = technical_details(error)
    if isinstance(error, OperationCancelled):
        return UserMessage("progress.cancelled")
    if isinstance(error, ActiveServerAlreadyExists):
        return UserMessage("errors.another_server_running", {"server_id": error.active_server_id}, details)
    runtime = _describe_runtime_error(error, details)
    if runtime is not None:
        return runtime
    creation = _describe_creation_error(error, details)
    if creation is not None:
        return creation
    return UserMessage("errors.unexpected", {}, details)


def error_tone(error: BaseException) -> str:
    """Return the banner tone for ``error``: a cancelled operation is a notice, not an error."""
    return "notice" if isinstance(error, OperationCancelled) else "error"


def _describe_runtime_error(error: BaseException, details: str) -> UserMessage | None:
    """Messages for starting, stopping and commanding a server."""
    if isinstance(error, ServerStartFailed):
        if isinstance(error.__cause__, ProcessGuardUnavailable):
            return UserMessage("errors.process_guard", {"server_id": error.server_id}, details)
        return UserMessage("errors.start_failed", {"server_id": error.server_id}, details)
    if isinstance(error, ServerStopTimedOut):
        return UserMessage(
            "errors.stop_timed_out", {"server_id": error.server_id, "timeout": f"{error.timeout:g}"}, details
        )
    if isinstance(error, ServerStopFailed):
        return UserMessage("errors.stop_failed", {"server_id": error.server_id}, details)
    if isinstance(error, EulaNotAccepted):
        return UserMessage("errors.eula_not_accepted", {"server_id": error.server_id}, details)
    if isinstance(error, JavaVersionTooOld):
        return UserMessage(
            "errors.java_too_old",
            {"server_id": error.server_id, "required": error.required_major, "found": error.found_major},
            details,
        )
    if isinstance(error, JavaNotFound):
        return UserMessage("errors.java_not_found", {}, details)
    if isinstance(error, InvalidJavaExecutable):
        return UserMessage("errors.invalid_java", {"executable": error.executable}, details)
    if isinstance(error, ServerWorldInUse):
        return UserMessage("errors.world_in_use", {"server_id": error.server_id, "world": error.world}, details)
    if isinstance(error, ServerNotRunning):
        return UserMessage("errors.server_not_running", {"server_id": error.server_id}, details)
    if isinstance(error, InvalidServerCommand):
        return UserMessage("errors.invalid_command", {}, details)
    if isinstance(error, ServerCommandFailed):
        return UserMessage("errors.command_failed", {"server_id": error.server_id}, details)
    if isinstance(error, ServerPortInUse):
        return UserMessage("errors.server_port_in_use", {"server_id": error.server_id, "port": error.port}, details)
    if isinstance(error, InvalidServerProperties):
        return UserMessage("errors.invalid_properties", {}, details)
    if isinstance(error, BackupNotPossible):
        return UserMessage("errors.backup_not_possible", {"server_id": error.server_id}, details)
    if isinstance(error, BackupFailed):
        return UserMessage("errors.backup_failed", {"server_id": error.server_id, "reason": error.reason}, details)
    if isinstance(error, CatalogUnavailable):
        return UserMessage("errors.catalog_unavailable", {"reason": error.reason}, details)
    if isinstance(error, PortMappingError):
        return UserMessage("errors.port_mapping_failed", {"reason": error.reason}, details)
    if isinstance(error, InternetCheckUnavailable):
        return UserMessage("errors.internet_check_unavailable", {"reason": error.reason}, details)
    if isinstance(error, InvalidPlayerName):
        return UserMessage("errors.invalid_player_name", {"name": error.name}, details)
    if isinstance(error, PlayerNotFound):
        return UserMessage("errors.player_not_found", {"name": error.name}, details)
    if isinstance(error, PlayerLookupUnavailable):
        return UserMessage("errors.player_lookup_unavailable", {"reason": error.reason}, details)
    if isinstance(error, PlayerListsBusy):
        return UserMessage("errors.player_lists_busy", {}, details)
    if isinstance(error, InvalidTask):
        return UserMessage("errors.invalid_task", {"reason": str(error)}, details)
    if isinstance(error, InvalidWebhook):
        return UserMessage("errors.invalid_webhook", {}, details)
    if isinstance(error, DiscordUnavailable):
        return UserMessage("errors.discord_unavailable", {"reason": error.reason}, details)
    if isinstance(error, AppUpdateUnavailable):
        return UserMessage("errors.app_update", {"reason": error.reason}, details)
    if isinstance(error, ServerInstallFailed):
        return UserMessage("errors.install_failed", {"reason": error.reason}, details)
    if isinstance(error, ConfigChangedOnDisk):
        return UserMessage("errors.config_changed", {"name": error.name}, details)
    if isinstance(error, UnsupportedTextFile):
        return UserMessage("errors.text_file", {"name": error.name, "reason": error.reason}, details)
    if isinstance(error, DownloadFailed):
        return UserMessage("errors.download_failed", {"file_name": error.file_name, "reason": error.reason}, details)
    if isinstance(error, WorldNotFound):
        return UserMessage("errors.world_not_found", {"name": error.name}, details)
    if isinstance(error, WorldAlreadyExists):
        return UserMessage("errors.world_exists", {"name": error.name}, details)
    if isinstance(error, WorldIsActive):
        return UserMessage("errors.world_is_active", {"name": error.name}, details)
    if isinstance(error, InvalidWorldName):
        return UserMessage("errors.invalid_world_name", {"name": error.name}, details)
    if isinstance(error, InvalidWorldSource):
        return UserMessage("errors.invalid_world_source", {"reason": error.reason}, details)
    if isinstance(error, BackupNotFound):
        return UserMessage("errors.backup_not_found", {}, details)
    if isinstance(error, ServerIsRunning):
        return UserMessage("errors.server_is_running", {"server_id": error.server_id}, details)
    if isinstance(error, ServerFilesRemovalFailed):
        return UserMessage(
            "errors.files_removal_failed", {"directory": error.directory, "reason": error.reason}, details
        )
    if isinstance(error, InvalidSettings):
        return UserMessage("errors.invalid_settings", {"reason": str(error)}, details)
    if isinstance(error, InvalidBackupSchedule):
        return UserMessage(
            "errors.invalid_schedule",
            {
                "min_hours": INTERVAL_HOURS_RANGE[0],
                "max_hours": INTERVAL_HOURS_RANGE[1],
                "min_keep": KEEP_RANGE[0],
                "max_keep": KEEP_RANGE[1],
            },
            details,
        )
    if isinstance(error, ServerConfigurationNotFound):
        return UserMessage("errors.server_not_found", {"server_id": error.server_id}, details)
    return None


FAILURE_KEYS = {
    FailureKind.START_TIMEOUT: "dashboard.failure.start_timeout",
    FailureKind.UNEXPECTED_EXIT: "dashboard.failure.unexpected_exit",
}
HINT_KEYS = {hint: f"hint.{hint.value}" for hint in FailureHint}


def describe_failure(failure: ServerFailure) -> UserMessage:
    """Describe a failed run: what happened, the likely cause, and the evidence as details."""
    lines: list[str] = []
    if failure.exit_code is not None:
        lines.append(f"exit code: {failure.exit_code}")
    lines.extend(failure.output_tail)
    return UserMessage(
        FAILURE_KEYS[failure.kind],
        {
            "server_id": failure.server_id,
            "exit_code": "-" if failure.exit_code is None else failure.exit_code,
            "hint_key": HINT_KEYS[failure.hint],
        },
        "\n".join(lines),
    )


def _describe_creation_error(error: BaseException, details: str) -> UserMessage | None:
    """Messages for creating a server; rollback failures always name what was left behind."""
    if isinstance(error, ServerCreationRollbackFailed):
        leftovers = leftover_paths(error.provisioning_error)
        return UserMessage(
            "errors.creation_rollback_failed",
            {"server_id": error.server_id, "leftovers": ", ".join(leftovers) or "-"},
            details,
        )
    if isinstance(error, ProvisioningRollbackFailed):
        return UserMessage(
            "errors.provisioning_rollback_failed",
            {"server_id": error.server_id, "leftovers": ", ".join(error.leftovers) or "-"},
            details,
        )
    if isinstance(error, ServerConfigurationAlreadyExists):
        return UserMessage("errors.server_id_taken", {"server_id": error.server_id}, details)
    if isinstance(error, ServerDirectoryInUse):
        return UserMessage(
            "errors.directory_in_use", {"directory": error.directory, "server_id": error.owner_server_id}, details
        )
    if isinstance(error, ServerDirectoryAlreadyExists):
        return UserMessage("errors.directory_exists", {"directory": error.directory}, details)
    if isinstance(error, ServerJarAlreadyExists):
        return UserMessage("errors.jar_exists", {"directory": error.directory, "jar_file": error.jar_file}, details)
    if isinstance(error, InvalidSourceJar):
        return UserMessage("errors.invalid_source_jar", {"reason": error.reason}, details)
    if isinstance(error, InvalidServerConfiguration):
        return UserMessage("errors.invalid_configuration", {"reason": str(error)}, details)
    if isinstance(error, ServerProvisioningError):
        return UserMessage("errors.provisioning_failed", {}, details)
    if isinstance(error, ServerConfigurationStorageError):
        return UserMessage("errors.storage_failed", {}, details)
    return None


def leftover_paths(error: BaseException) -> tuple[str, ...]:
    """Return paths a failed provisioning step reported as left on disk, if any."""
    return error.leftovers if isinstance(error, ServerProvisioningError) else ()


def technical_details(error: BaseException) -> str:
    """Return ``Type: message`` for the error and each cause, outermost first."""
    parts: list[str] = []
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        text = str(current)
        parts.append(f"{type(current).__name__}: {text}" if text else type(current).__name__)
        current = current.__cause__ or current.__context__
    return "\n".join(parts)
