"""Run the NeoForge installer in a new server folder (ADR 0011).

``java -jar neoforge-<version>-installer.jar --installServer`` downloads the libraries NeoForge
needs (from NeoForge's and Mojang's servers) into ``libraries/`` and writes
``libraries/net/neoforged/neoforge/<version>/win_args.txt``, which MCServer then starts the server
with (``java @…/win_args.txt nogui``), like NeoForge's own ``run.bat``. The installer's output goes
to ``.mcserver/install.log``. Nothing in the folder is deleted, also when installing fails.
"""

from __future__ import annotations

import logging
import subprocess  # nosec B404 (runs Java with a fixed argument list, no shell)
import time
from pathlib import Path

from mcserver.application.ports import JavaRuntimeProvider
from mcserver.application.progress import CancelToken
from mcserver.application.server_installers import ServerInstallFailed
from mcserver.domain.java_requirements import parse_minecraft_version, required_java_major
from mcserver.domain.server_configuration import is_safe_name
from mcserver.infrastructure.java_runtime import NO_CONSOLE_WINDOW
from mcserver.infrastructure.server_data import DATA_DIRECTORY

_logger = logging.getLogger(__name__)

INSTALL_TIMEOUT_SECONDS = 20 * 60
LOG_FILE = "install.log"
ARGUMENTS_GLOB = "libraries/net/neoforged/neoforge/*/win_args.txt"


class NeoForgeInstaller:
    """``ServerInstaller`` for NeoForge installers."""

    def __init__(
        self, servers_directory: Path, java: JavaRuntimeProvider, timeout: float = INSTALL_TIMEOUT_SECONDS
    ) -> None:
        """Install inside ``servers_directory`` with the Java ``java`` finds for the Minecraft version."""
        self._root = servers_directory.resolve()
        self._java = java
        self._timeout = timeout

    def install(
        self, directory: str, installer_jar: str, minecraft_version: str | None, cancel: CancelToken | None = None
    ) -> str:
        """Run the installer and return the arguments file it wrote, relative to the server folder."""
        if not is_safe_name(directory) or not is_safe_name(installer_jar) or not installer_jar.endswith(".jar"):
            raise ServerInstallFailed("unsafe folder or file name")
        folder = self._root / directory
        if not (folder / installer_jar).is_file():
            raise ServerInstallFailed(f"{installer_jar} is missing")
        version = parse_minecraft_version(minecraft_version) if minecraft_version else None
        java = self._java.find(required_java_major(version))
        log_folder = folder / DATA_DIRECTORY
        log_folder.mkdir(exist_ok=True)
        log_path = log_folder / LOG_FILE
        command = [java.executable, "-jar", installer_jar, "--installServer"]
        _logger.info("Installing NeoForge in %s with %s.", folder, java.executable)
        with log_path.open("w", encoding="utf-8", errors="replace") as log:
            process = subprocess.Popen(  # nosec B603 (fixed argument list: Java, the installer, one flag)
                command,
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=NO_CONSOLE_WINDOW,
            )
            started = time.monotonic()
            while process.poll() is None:
                if cancel is not None and cancel.cancelled:
                    process.terminate()
                    process.wait(30)
                    raise ServerInstallFailed("the installation was cancelled")
                if time.monotonic() - started > self._timeout:
                    process.kill()
                    process.wait(30)
                    raise ServerInstallFailed("the installer did not finish in time")
                time.sleep(0.5)
        if process.returncode != 0:
            raise ServerInstallFailed(f"the installer stopped with code {process.returncode}: {_tail(log_path)}")
        return self.arguments_file(folder, installer_jar)

    @staticmethod
    def arguments_file(folder: Path, installer_jar: str) -> str:
        """Return the ``win_args.txt`` the installer wrote (the one for its own version when several exist)."""
        found = sorted(folder.glob(ARGUMENTS_GLOB))
        version = installer_jar.removeprefix("neoforge-").removesuffix("-installer.jar")
        matching = [path for path in found if path.parent.name == version] or found
        if not matching:
            raise ServerInstallFailed("the installer did not create the server start files")
        return matching[-1].relative_to(folder).as_posix()


def _tail(path: Path, lines: int = 5) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return "no output"
    return " | ".join(text[-lines:]) or "no output"


__all__ = ["INSTALL_TIMEOUT_SECONDS", "NeoForgeInstaller"]
