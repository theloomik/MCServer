"""Players a server lets in, makes operators or bans: names, UUIDs and the three list files (players)."""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum

PLAYER_NAME = re.compile(r"^\.?[A-Za-z0-9_]{1,16}$")
"""Java names are letters, digits and ``_`` (up to 16); Bedrock players via Geyser get a ``.`` prefix."""
MAX_REASON_LENGTH = 100
OPERATOR_LEVELS = (1, 2, 3, 4)
DEFAULT_OPERATOR_LEVEL = 4


class InvalidPlayerName(ValueError):
    """Raised for a name that is not a Minecraft player name."""

    def __init__(self, name: str) -> None:
        """Describe the rejected name."""
        self.name = name
        super().__init__(f"{name!r} is not a Minecraft player name.")


class PlayerList(str, Enum):
    """The player lists a Minecraft server keeps, each in its own JSON file."""

    WHITELIST = "whitelist"
    OPERATORS = "operators"
    BANNED = "banned"

    @property
    def file_name(self) -> str:
        """Return the file the server keeps this list in."""
        return _FILES[self]


_FILES = {
    PlayerList.WHITELIST: "whitelist.json",
    PlayerList.OPERATORS: "ops.json",
    PlayerList.BANNED: "banned-players.json",
}


@dataclass(frozen=True, slots=True)
class PlayerRecord:
    """One entry of a player list; ``extra`` keeps fields MCServer does not edit, so they survive a save."""

    name: str
    uuid: str
    level: int | None = None
    """Operator level (operators only)."""
    reason: str | None = None
    """Why the player is banned (bans only)."""
    extra: Mapping[str, object] = field(default_factory=dict, compare=False, hash=False)


def validate_player_name(name: str) -> str:
    """Return ``name`` without surrounding spaces; raise ``InvalidPlayerName`` if it is not a player name."""
    cleaned = name.strip()
    if not PLAYER_NAME.match(cleaned):
        raise InvalidPlayerName(name)
    return cleaned


def clean_reason(reason: str) -> str:
    """Return a ban or kick reason on one line, at most ``MAX_REASON_LENGTH`` characters."""
    return " ".join(reason.split())[:MAX_REASON_LENGTH]


def offline_uuid(name: str) -> str:
    """Return the UUID an offline-mode server gives ``name`` (Java's ``nameUUIDFromBytes``, version 3)."""
    digest = bytearray(hashlib.md5(f"OfflinePlayer:{name}".encode(), usedforsecurity=False).digest())
    digest[6] = (digest[6] & 0x0F) | 0x30
    digest[8] = (digest[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(digest)))


def dashed_uuid(value: str) -> str:
    """Return ``value`` (with or without dashes) in the dashed form the list files use; raise ``ValueError``."""
    return str(uuid.UUID(value.strip()))


def same_player(record: PlayerRecord, name: str) -> bool:
    """Return whether ``record`` is the player called ``name`` (names are not case-sensitive)."""
    return record.name.lower() == name.lower()


__all__ = [
    "DEFAULT_OPERATOR_LEVEL",
    "InvalidPlayerName",
    "MAX_REASON_LENGTH",
    "OPERATOR_LEVELS",
    "PLAYER_NAME",
    "PlayerList",
    "PlayerRecord",
    "clean_reason",
    "dashed_uuid",
    "offline_uuid",
    "same_player",
    "validate_player_name",
]
