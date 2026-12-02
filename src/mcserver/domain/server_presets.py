"""Ready-made starting points: server templates and tuned Java options (server types, performance)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class ServerTemplate:
    """``server.properties`` values (and a memory suggestion) a new server starts with."""

    key: str
    properties: Mapping[str, str] = field(default_factory=dict)
    memory_mb: int | None = None


TEMPLATES: tuple[ServerTemplate, ...] = (
    ServerTemplate("default"),
    ServerTemplate(
        "survival_friends",
        MappingProxyType(
            {
                "gamemode": "survival",
                "difficulty": "normal",
                "pvp": "true",
                "max-players": "10",
                "white-list": "true",
                "enforce-whitelist": "true",
                "view-distance": "10",
                "simulation-distance": "10",
            }
        ),
        4096,
    ),
    ServerTemplate(
        "creative",
        MappingProxyType(
            {
                "gamemode": "creative",
                "force-gamemode": "true",
                "difficulty": "peaceful",
                "pvp": "false",
                "spawn-monsters": "false",
            }
        ),
        3072,
    ),
    ServerTemplate(
        "weak_pc",
        MappingProxyType(
            {
                "max-players": "5",
                "view-distance": "6",
                "simulation-distance": "4",
                "sync-chunk-writes": "false",
            }
        ),
        2048,
    ),
)
"""In the order offered; ``default`` changes nothing."""


def template(key: str) -> ServerTemplate:
    """Return the template ``key`` (``default`` for an unknown key)."""
    return next((item for item in TEMPLATES if item.key == key), TEMPLATES[0])


OPTIMIZED_JVM_ARGUMENTS: tuple[str, ...] = (
    "-XX:+UseG1GC",
    "-XX:+ParallelRefProcEnabled",
    "-XX:MaxGCPauseMillis=200",
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:+DisableExplicitGC",
    "-XX:+AlwaysPreTouch",
    "-XX:G1NewSizePercent=30",
    "-XX:G1MaxNewSizePercent=40",
    "-XX:G1HeapRegionSize=8M",
    "-XX:G1ReservePercent=20",
    "-XX:G1HeapWastePercent=5",
    "-XX:G1MixedGCCountTarget=4",
    "-XX:InitiatingHeapOccupancyPercent=15",
    "-XX:G1MixedGCLiveThresholdPercent=90",
    "-XX:G1RSetUpdatingPauseTimePercent=5",
    "-XX:SurvivorRatio=32",
    "-XX:+PerfDisableSharedMem",
    "-XX:MaxTenuringThreshold=1",
)
"""Aikar's widely used G1 garbage-collector settings for Minecraft servers (fewer lag spikes)."""

_OPTIMIZED_NAMES = frozenset(argument.split("=")[0] for argument in OPTIMIZED_JVM_ARGUMENTS)


def _name(argument: str) -> str:
    return argument.split("=")[0]


def uses_optimized_arguments(arguments: tuple[str, ...]) -> bool:
    """Return whether every optimised option is present."""
    present = {_name(argument) for argument in arguments}
    return _OPTIMIZED_NAMES <= present


def with_optimized_arguments(arguments: tuple[str, ...], enabled: bool) -> tuple[str, ...]:
    """Return ``arguments`` with the optimised options added (replacing any of the same name) or removed."""
    others = tuple(argument for argument in arguments if _name(argument) not in _OPTIMIZED_NAMES)
    return (*OPTIMIZED_JVM_ARGUMENTS, *others) if enabled else others


__all__ = [
    "OPTIMIZED_JVM_ARGUMENTS",
    "TEMPLATES",
    "ServerTemplate",
    "template",
    "uses_optimized_arguments",
    "with_optimized_arguments",
]
