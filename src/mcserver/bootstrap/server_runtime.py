"""Manual dependency wiring for a configured Minecraft server runtime."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from types import TracebackType

from mcserver.application.auto_restart import AutoRestartPolicy
from mcserver.application.backup_schedule import ScheduledBackups
from mcserver.application.backups import BackupService
from mcserver.application.discord import DiscordNotifier
from mcserver.application.errors import ServerStopTimedOut
from mcserver.application.jar_updates import JarUpdates
from mcserver.application.java_setup import JavaSetup
from mcserver.application.player_stats import PlayerSessions
from mcserver.application.players import PlayerManagement
from mcserver.application.ports import JavaRuntimeProvider, Scheduler, ServerConfigurationRepository
from mcserver.application.public_access import PublicAccess
from mcserver.application.server_activity import ServerActivity
from mcserver.application.server_address import ServerAddressLookup
from mcserver.application.server_adoption import ServerAdoption
from mcserver.application.server_catalog import CatalogSource, ServerJarCatalog, ServerType
from mcserver.application.server_coordinator import (
    DEFAULT_STARTUP_TIMEOUT_SECONDS,
    DEFAULT_STOP_TIMEOUT_SECONDS,
    ServerCoordinator,
)
from mcserver.application.server_creation import ServerCreation
from mcserver.application.server_events import ServerEvent, ServerEvents
from mcserver.application.server_health import ServerHealth
from mcserver.application.server_management import ServerManagement
from mcserver.application.server_metrics import ServerMetrics
from mcserver.application.server_output import DEFAULT_OUTPUT_CAPACITY, ServerOutputBuffer
from mcserver.application.server_properties import ServerPropertiesService
from mcserver.application.server_provisioning import ServerProvisioning
from mcserver.application.server_tasks import ServerTasks
from mcserver.application.server_text_files import ServerTextFiles
from mcserver.application.settings import SettingsService
from mcserver.application.worlds import WorldService
from mcserver.infrastructure.discord_webhook import DiscordWebhookSender, FileDiscordSettings
from mcserver.infrastructure.internet_check import WebInternetCheck
from mcserver.infrastructure.java_runtime import JavaRuntimeResolver
from mcserver.infrastructure.legacy_import import LegacyFileServerConfigurationSource
from mcserver.infrastructure.mojang_profiles import MojangProfiles
from mcserver.infrastructure.neoforge_installer import NeoForgeInstaller
from mcserver.infrastructure.network import lan_ipv4_address
from mcserver.infrastructure.player_files import FilePlayerListStore, FileSessionLog
from mcserver.infrastructure.psutil_metrics import PsutilProcessMetrics
from mcserver.infrastructure.recycle_bin import RecycleBinServerFilesRemover
from mcserver.infrastructure.server_catalog_http import (
    DownloadCache,
    FabricCatalog,
    HttpClient,
    MojangCatalog,
    NeoForgeCatalog,
    PaperCatalog,
    PurpurCatalog,
)
from mcserver.infrastructure.server_configuration import (
    ConfiguredServerRunnerFactory,
    LegacyServerConfigurationRepository,
)
from mcserver.infrastructure.server_configuration_store import (
    JsonServerConfigurationRepository,
    StoredServerLaunchSettings,
)
from mcserver.infrastructure.server_data import ServerFolders
from mcserver.infrastructure.server_files import LocalServerFilesystem
from mcserver.infrastructure.server_folders import LocalServerFolderAdoption
from mcserver.infrastructure.server_properties_file import FileServerPropertiesStore
from mcserver.infrastructure.session_markers import FileSessionMarkerStore
from mcserver.infrastructure.settings_store import JsonApplicationSettingsStore
from mcserver.infrastructure.task_store import FileTaskStore
from mcserver.infrastructure.text_files import LocalTextFiles
from mcserver.infrastructure.upnp import UpnpPortMapper
from mcserver.infrastructure.windows_job import ProcessGuard, default_process_guard
from mcserver.infrastructure.world_folders import LocalWorldStore
from mcserver.infrastructure.zip_backup_store import ZipBackupStore


@dataclass(frozen=True, slots=True)
class ServerRuntime:
    """The composed objects a presentation layer needs to control and observe servers.

    The runtime owns its parts: whoever builds it calls ``close`` (or uses it
    as a context manager) when the application shuts down.
    """

    coordinator: ServerCoordinator
    output: ServerOutputBuffer
    configurations: ServerConfigurationRepository
    management: ServerManagement
    """Configuration use cases sharing ``configurations`` (the same repository instance)."""
    provisioning: ServerProvisioning
    """Server file preparation reading from ``configurations`` (the same repository instance)."""
    server_creation: ServerCreation
    """One-step creation built from ``management`` and ``provisioning`` above."""
    java: JavaSetup
    """Java detection and the user's executable choice; looked up again on every start."""
    health: ServerHealth
    """Unclean-shutdown incidents from the previous session."""
    settings: SettingsService
    """Application settings, already applied to Java detection and the coordinator's timeouts."""
    adoption: ServerAdoption
    """Registers or copies existing server folders (M2-BE-04)."""
    properties: ServerPropertiesService
    """Reads and changes ``server.properties`` (M3-BE-01)."""
    metrics: ServerMetrics
    """CPU, memory and uptime of the running server (M3-BE-02)."""
    backups: BackupService
    """Backups and restores (M3-BE-03)."""
    activity: ServerActivity
    """Players online and tick rate read from console output (M3-BE-04)."""
    auto_restart: AutoRestartPolicy
    """Opt-in restart after a crash (M3-BE-05)."""
    address: ServerAddressLookup
    """LAN address and port players connect to (M3-GUI-05)."""
    scheduled_backups: ScheduledBackups
    """Backups made automatically while a server runs (ADR 0008)."""
    worlds: WorldService
    """World folders of each server (M3-BE-07)."""
    jar_catalog: ServerJarCatalog
    """Official Paper and Vanilla server JARs, downloaded and verified (M3-BE-06)."""
    public_access: PublicAccess | None = None
    """Opens the server port on the router (UPnP) and checks it from the internet; closed again on exit."""
    players: PlayerManagement | None = None
    """Whitelist, operators, bans and kicks."""
    player_sessions: PlayerSessions | None = None
    """Join and leave history for play-time statistics."""
    tasks: ServerTasks | None = None
    """Scheduled restarts and commands of each server."""
    text_files: ServerTextFiles | None = None
    """Logs, crash reports and config files of each server."""
    jar_updates: JarUpdates | None = None
    """Newer Paper and Purpur builds, installed after a backup."""
    server_events: ServerEvents | None = None
    """Starts, stops, crashes, joins, leaves and lag, for notifications and Discord."""
    discord: DiscordNotifier | None = None
    """Per-server Discord webhook messages (opt-in)."""

    def close(self, timeout: float | None = None) -> bool:
        """Stop the active server gracefully, then end output delivery; never kills (ADR 0006).

        ``timeout`` defaults to the coordinator's stop timeout. Returns whether
        no server is left running and the output dispatcher has ended. If the
        stop times out the server keeps running and ``False`` is returned; when
        the application process then ends, the Windows Job Object terminates
        it and its session marker stays for the next launch. Other stop errors
        are re-raised after the output buffer was closed.
        """
        stopped = True
        try:
            self.coordinator.stop_server(timeout)
        except ServerStopTimedOut:
            stopped = False
        finally:
            dispatcher_stopped = self.output.close(10.0 if timeout is None else max(timeout, 1.0))
            if self.public_access is not None:
                self.public_access.close_all()
        return stopped and dispatcher_stopped

    def __enter__(self) -> "ServerRuntime":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()


def build_server_runtime(
    servers_directory: Path,
    java_resolver: JavaRuntimeProvider | None = None,
    output_capacity: int = DEFAULT_OUTPUT_CAPACITY,
    *,
    scheduler: Scheduler | None = None,
    startup_timeout: float | None = None,
    stop_timeout: float | None = None,
    process_guard_factory: Callable[[], ProcessGuard] = default_process_guard,
) -> ServerRuntime:
    """Build a coordinator whose runners publish console output to a shared buffer.

    Java is not resolved here: the runner factory looks it up on every start,
    so a missing Java no longer prevents building the runtime (M1-BE-05).
    Stored application settings are applied: the Java executable, and the
    start and stop timeouts unless ``startup_timeout`` / ``stop_timeout`` are
    given explicitly (tests and tools).
    Servers are launched only from the versioned configuration store
    (``runtime.configurations``). Servers of MCServer 0.9.1 are launched after
    they were imported with ``management.import_legacy_servers`` (ADR 0009).
    """
    output = ServerOutputBuffer(output_capacity)
    configurations = JsonServerConfigurationRepository(servers_directory)
    settings_source = StoredServerLaunchSettings(configurations, servers_directory)
    resolver = java_resolver or JavaRuntimeResolver.for_current_application()
    factory = ConfiguredServerRunnerFactory(
        settings_source, resolver, output_sink=output, process_guard_factory=process_guard_factory
    )
    markers = FileSessionMarkerStore(servers_directory, configurations)
    coordinator = ServerCoordinator(
        factory,
        scheduler=scheduler,
        markers=markers,
        startup_timeout=DEFAULT_STARTUP_TIMEOUT_SECONDS if startup_timeout is None else startup_timeout,
        stop_timeout=DEFAULT_STOP_TIMEOUT_SECONDS if stop_timeout is None else stop_timeout,
    )
    management = build_server_management(
        servers_directory, configurations, active_server=lambda: coordinator.active_server_id
    )
    provisioning = build_server_provisioning(servers_directory, configurations)
    settings = SettingsService(JsonApplicationSettingsStore(servers_directory), resolver, coordinator)
    settings.apply(include_timeouts=startup_timeout is None and stop_timeout is None)
    properties = ServerPropertiesService(
        FileServerPropertiesStore(servers_directory, configurations), lambda: coordinator.active_server_id
    )
    backup_store = ZipBackupStore(servers_directory)
    backups = BackupService(configurations, coordinator, backup_store)
    activity = ServerActivity(lambda server_id: _max_players(properties, server_id))
    output.subscribe(activity.on_line, replay=False)
    folders = ServerFolders(servers_directory, configurations)
    player_sessions = PlayerSessions(FileSessionLog(folders))
    output.subscribe(player_sessions.on_line, replay=False)
    server_events = ServerEvents()
    output.subscribe(server_events.on_line, replay=False)
    discord = DiscordNotifier(FileDiscordSettings(folders), DiscordWebhookSender(), _plain_event_text)
    server_events.subscribe(discord.on_event)
    address = ServerAddressLookup(properties, lan_ipv4_address)
    jar_catalog = _jar_catalog(servers_directory)
    return ServerRuntime(
        coordinator=coordinator,
        output=output,
        configurations=configurations,
        management=management,
        provisioning=provisioning,
        server_creation=ServerCreation(
            management, provisioning, {ServerType.NEOFORGE.value: NeoForgeInstaller(servers_directory, resolver)}
        ),
        java=JavaSetup(resolver),
        health=ServerHealth(markers),
        settings=settings,
        adoption=ServerAdoption(management, LocalServerFolderAdoption(servers_directory)),
        properties=properties,
        metrics=ServerMetrics(coordinator, PsutilProcessMetrics(), configurations, monotonic),
        backups=backups,
        scheduled_backups=ScheduledBackups(backup_store, backups, coordinator),
        jar_catalog=jar_catalog,
        worlds=WorldService(
            configurations, LocalWorldStore(servers_directory), properties, lambda: coordinator.active_server_id
        ),
        activity=activity,
        auto_restart=AutoRestartPolicy(lambda: settings.current.auto_restart),
        address=address,
        public_access=PublicAccess(address, lan_ipv4_address, UpnpPortMapper(), WebInternetCheck()),
        players=PlayerManagement(FilePlayerListStore(folders), properties, coordinator, MojangProfiles()),
        player_sessions=player_sessions,
        tasks=ServerTasks(FileTaskStore(folders)),
        text_files=ServerTextFiles(LocalTextFiles(folders), lambda: coordinator.active_server_id),
        jar_updates=JarUpdates(
            management,
            jar_catalog,
            backups,
            LocalServerFilesystem(servers_directory).install_jar,
            lambda: coordinator.active_server_id,
        ),
        server_events=server_events,
        discord=discord,
    )


def _plain_event_text(event: ServerEvent) -> str:
    """English text for Discord until the GUI sets its own language."""
    player = f" {event.player}" if event.player else ""
    return f"{event.server_id}: {event.kind.value.replace('_', ' ')}{player}"


def _jar_catalog(servers_directory: Path) -> ServerJarCatalog:
    client = HttpClient()
    sources: dict[ServerType, CatalogSource] = {
        ServerType.PAPER: PaperCatalog(client),
        ServerType.VANILLA: MojangCatalog(client),
        ServerType.PURPUR: PurpurCatalog(client),
        ServerType.FABRIC: FabricCatalog(client),
        ServerType.NEOFORGE: NeoForgeCatalog(client),
    }
    return ServerJarCatalog(sources, DownloadCache(servers_directory, client))


def _max_players(properties: ServerPropertiesService, server_id: str) -> int | None:
    value = properties.load(server_id).values.get("max-players", "").strip()
    return int(value) if value.isdigit() else None


def build_server_creation(
    servers_directory: Path, repository: ServerConfigurationRepository | None = None
) -> ServerCreation:
    """Build one-step server creation for ``servers_directory`` without resolving Java.

    Management and provisioning share one repository instance; pass
    ``repository`` to share an existing one, as ``build_server_runtime`` does.
    """
    configurations = JsonServerConfigurationRepository(servers_directory) if repository is None else repository
    return ServerCreation(
        build_server_management(servers_directory, configurations),
        build_server_provisioning(servers_directory, configurations),
    )


def build_server_provisioning(
    servers_directory: Path, repository: ServerConfigurationRepository | None = None
) -> ServerProvisioning:
    """Build server file provisioning for ``servers_directory`` without resolving Java.

    Pass ``repository`` to share an existing repository instance, as
    ``build_server_runtime`` does.
    """
    configurations = JsonServerConfigurationRepository(servers_directory) if repository is None else repository
    return ServerProvisioning(configurations, LocalServerFilesystem(servers_directory))


def build_server_management(
    servers_directory: Path,
    repository: ServerConfigurationRepository | None = None,
    *,
    active_server: Callable[[], str | None] = lambda: None,
) -> ServerManagement:
    """Build configuration use cases for ``servers_directory`` without resolving Java.

    Pass ``repository`` to share an existing repository instance (as
    ``build_server_runtime`` does); within one process, use a single instance
    per servers directory so writes stay serialised. Legacy import only runs
    when ``import_legacy_servers`` is called.
    """
    configurations = JsonServerConfigurationRepository(servers_directory) if repository is None else repository
    legacy_source = LegacyFileServerConfigurationSource(LegacyServerConfigurationRepository(servers_directory))
    return ServerManagement(
        configurations,
        legacy_source,
        active_server=active_server,
        files_remover=RecycleBinServerFilesRemover(servers_directory),
    )


def build_server_coordinator(
    servers_directory: Path, java_resolver: JavaRuntimeResolver | None = None
) -> ServerCoordinator:
    """Build a coordinator that creates runners from existing configuration and Java.

    Prefer ``build_server_runtime`` when console output is needed; this
    coordinator's output buffer has no subscribers, so no dispatcher starts.
    """
    return build_server_runtime(servers_directory, java_resolver).coordinator
