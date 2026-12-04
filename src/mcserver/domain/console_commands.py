"""Command suggestions for the console: common vanilla (and Paper) commands, with player names filled in."""

from __future__ import annotations

from collections.abc import Iterable

COMMANDS = (
    "help",
    "list",
    "say ",
    "save-all",
    "save-all flush",
    "stop",
    "seed",
    "tps",
    "plugins",
    "time set day",
    "time set night",
    "time set noon",
    "weather clear",
    "weather rain",
    "weather thunder",
    "difficulty peaceful",
    "difficulty easy",
    "difficulty normal",
    "difficulty hard",
    "whitelist on",
    "whitelist off",
    "whitelist list",
    "whitelist reload",
    "gamerule keepInventory true",
    "gamerule doDaylightCycle false",
    "gamerule playersSleepingPercentage ",
    "setworldspawn",
    "worldborder set ",
    "banlist",
)
PLAYER_COMMANDS = (
    "kick {name}",
    "ban {name}",
    "pardon {name}",
    "op {name}",
    "deop {name}",
    "whitelist add {name}",
    "whitelist remove {name}",
    "tell {name} ",
    "tp {name} ",
    "give {name} ",
    "gamemode survival {name}",
    "gamemode creative {name}",
    "gamemode adventure {name}",
    "gamemode spectator {name}",
    "xp add {name} ",
    "clear {name}",
    "kill {name}",
)
GENERIC_PLAYER_COMMANDS = tuple(command.split(" {name}")[0] + " " for command in PLAYER_COMMANDS)


def suggestions(players: Iterable[str] = ()) -> tuple[str, ...]:
    """Return every suggestion: the common commands, then each player command for each name."""
    names = sorted(set(players), key=str.lower)
    with_names = tuple(command.format(name=name) for name in names for command in PLAYER_COMMANDS)
    generic = tuple(dict.fromkeys(GENERIC_PLAYER_COMMANDS))
    return tuple(dict.fromkeys((*COMMANDS, *generic, *with_names)))


__all__ = ["COMMANDS", "PLAYER_COMMANDS", "suggestions"]
