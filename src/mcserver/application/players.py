"""Whitelist, operators and bans of a server, and kicking players (players).

While the server runs it owns ``whitelist.json``, ``ops.json`` and ``banned-players.json`` and
would overwrite edits to them, so changes are sent as console commands (``whitelist add``,
``op``, ``ban`` …) and the server writes the files itself. While it is stopped, MCServer edits the
files directly; a new entry needs the player's UUID, which comes from Mojang for online-mode
servers and is computed for offline-mode ones.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from mcserver.application.errors import ServerNotRunning
from mcserver.application.server_properties import ServerPropertiesService
from mcserver.domain.lifecycle import ServerState
from mcserver.domain.players import (
    DEFAULT_OPERATOR_LEVEL,
    PlayerList,
    PlayerRecord,
    clean_reason,
    offline_uuid,
    same_player,
    validate_player_name,
)

_logger = logging.getLogger(__name__)

BAN_SOURCE = "MCServer"
BAN_EXPIRES = "forever"
BAN_TIME_FORMAT = "%Y-%m-%d %H:%M:%S %z"
"""How the server writes ``created`` in ``banned-players.json``."""


class PlayerListsBusy(RuntimeError):
    """The server is starting or stopping: neither commands nor file edits are safe now."""

    def __init__(self, server_id: str) -> None:
        """Describe the server that is between states."""
        self.server_id = server_id
        super().__init__(f"Server '{server_id}' is starting or stopping.")


class PlayerNotFound(LookupError):
    """Mojang has no account with this name (online-mode servers need a real account)."""

    def __init__(self, name: str) -> None:
        """Describe the unknown name."""
        self.name = name
        super().__init__(f"There is no Minecraft account called {name!r}.")


class PlayerLookupUnavailable(RuntimeError):
    """Mojang's profile service could not be asked."""

    def __init__(self, reason: str) -> None:
        """Describe why the lookup failed."""
        self.reason = reason
        super().__init__(reason)


class PlayerListStore(Protocol):
    """The three list files in a server folder."""

    def load(self, server_id: str, kind: PlayerList) -> tuple[PlayerRecord, ...]:
        """Return the entries of ``kind`` (none when the file is missing)."""

    def save(self, server_id: str, kind: PlayerList, records: tuple[PlayerRecord, ...]) -> None:
        """Write the entries of ``kind`` atomically."""


class ProfileLookup(Protocol):
    """Mojang's account service."""

    def uuid_for(self, name: str) -> tuple[str, str] | None:
        """Return the dashed UUID and correctly spelled name of ``name``, or ``None`` if there is no such account."""


class CoordinatorStatusView(Protocol):
    """What ``status()`` returns: the active server and its state."""

    @property
    def state(self) -> ServerState:
        """The lifecycle state of the active server."""

    @property
    def active_server_id(self) -> str | None:
        """The active server, if any."""


class CommandTarget(Protocol):
    """The coordinator: who runs, and sending commands to it."""

    def status(self) -> CoordinatorStatusView:
        """Return the active server and its state."""

    def send_command(self, server_id: str, command: str) -> None:
        """Send one console command to the running server."""


@dataclass(frozen=True, slots=True)
class PlayersOverview:
    """Everything the Players tab shows about the lists."""

    server_id: str
    whitelist: tuple[PlayerRecord, ...]
    operators: tuple[PlayerRecord, ...]
    banned: tuple[PlayerRecord, ...]
    whitelist_enabled: bool
    online_mode: bool
    running: bool
    """Changes go to the server as commands (``True``) or into the files (``False``)."""

    def records(self, kind: PlayerList) -> tuple[PlayerRecord, ...]:
        """Return the entries of ``kind``."""
        return {
            PlayerList.WHITELIST: self.whitelist,
            PlayerList.OPERATORS: self.operators,
            PlayerList.BANNED: self.banned,
        }[kind]


_ADD = {
    PlayerList.WHITELIST: "whitelist add {name}",
    PlayerList.OPERATORS: "op {name}",
    PlayerList.BANNED: "ban {name}",
}
_REMOVE = {
    PlayerList.WHITELIST: "whitelist remove {name}",
    PlayerList.OPERATORS: "deop {name}",
    PlayerList.BANNED: "pardon {name}",
}


class PlayerManagement:
    """Change the player lists through the running server or in the stopped server's files."""

    def __init__(
        self,
        store: PlayerListStore,
        properties: ServerPropertiesService,
        coordinator: CommandTarget,
        profiles: ProfileLookup,
    ) -> None:
        """Read and write lists through ``store``; ask ``profiles`` for UUIDs of online-mode players."""
        self._store = store
        self._properties = properties
        self._coordinator = coordinator
        self._profiles = profiles

    def overview(self, server_id: str) -> PlayersOverview:
        """Return the three lists and whether the whitelist and online mode are on."""
        values = self._properties.load(server_id).values
        return PlayersOverview(
            server_id,
            self._store.load(server_id, PlayerList.WHITELIST),
            self._store.load(server_id, PlayerList.OPERATORS),
            self._store.load(server_id, PlayerList.BANNED),
            values.get("white-list", "false").strip().lower() == "true",
            values.get("online-mode", "true").strip().lower() != "false",
            self._running(server_id),
        )

    def add(self, server_id: str, kind: PlayerList, name: str, reason: str = "") -> None:
        """Whitelist, make operator or ban ``name`` (``reason`` is used for bans)."""
        name = validate_player_name(name)
        reason = clean_reason(reason)
        if self._running(server_id):
            command = _ADD[kind].format(name=name)
            self._send(server_id, f"{command} {reason}" if kind is PlayerList.BANNED and reason else command)
            return
        records = self._store.load(server_id, kind)
        if any(same_player(record, name) for record in records):
            return
        player_uuid, spelled = self._identity(server_id, name)
        record = self._new_record(kind, spelled, player_uuid, reason)
        self._store.save(server_id, kind, (*records, record))

    def remove(self, server_id: str, kind: PlayerList, name: str) -> None:
        """Take ``name`` off the whitelist, the operators or the bans."""
        name = validate_player_name(name)
        if self._running(server_id):
            self._send(server_id, _REMOVE[kind].format(name=name))
            return
        records = self._store.load(server_id, kind)
        kept = tuple(record for record in records if not same_player(record, name))
        if kept != records:
            self._store.save(server_id, kind, kept)

    def kick(self, server_id: str, name: str, reason: str = "") -> None:
        """Disconnect ``name`` from the running server."""
        name = validate_player_name(name)
        reason = clean_reason(reason)
        if not self._running(server_id):
            raise ServerNotRunning(server_id)
        self._send(server_id, f"kick {name} {reason}" if reason else f"kick {name}")

    def set_whitelist(self, server_id: str, enabled: bool) -> None:
        """Turn the whitelist on or off (at once while running, otherwise from the next start)."""
        if self._running(server_id):
            self._send(server_id, "whitelist on" if enabled else "whitelist off")
            return
        self._properties.save(server_id, {"white-list": "true" if enabled else "false"})

    def _identity(self, server_id: str, name: str) -> tuple[str, str]:
        online = self._properties.load(server_id).values.get("online-mode", "true").strip().lower() != "false"
        if not online:
            return offline_uuid(name), name
        found = self._profiles.uuid_for(name)
        if found is None:
            raise PlayerNotFound(name)
        return found

    @staticmethod
    def _new_record(kind: PlayerList, name: str, player_uuid: str, reason: str) -> PlayerRecord:
        if kind is PlayerList.OPERATORS:
            return PlayerRecord(name, player_uuid, level=DEFAULT_OPERATOR_LEVEL, extra={"bypassesPlayerLimit": False})
        if kind is PlayerList.BANNED:
            created = datetime.now(timezone.utc).strftime(BAN_TIME_FORMAT)
            return PlayerRecord(
                name,
                player_uuid,
                reason=reason or None,
                extra={"created": created, "source": BAN_SOURCE, "expires": BAN_EXPIRES},
            )
        return PlayerRecord(name, player_uuid)

    def _running(self, server_id: str) -> bool:
        status = self._coordinator.status()
        if status.active_server_id != server_id:
            return False
        if status.state is ServerState.RUNNING:
            return True
        if status.state is ServerState.STOPPED:
            return False
        raise PlayerListsBusy(server_id)

    def _send(self, server_id: str, command: str) -> None:
        _logger.info("Players: sending %r to %s.", command.split(" ", 2)[:2], server_id)
        self._coordinator.send_command(server_id, command)


__all__ = [
    "CommandTarget",
    "PlayerListStore",
    "PlayerListsBusy",
    "PlayerLookupUnavailable",
    "PlayerManagement",
    "PlayerNotFound",
    "PlayersOverview",
    "ProfileLookup",
]
