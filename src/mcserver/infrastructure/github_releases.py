"""MCServer's own releases on GitHub (2.1).

The latest release is read from ``api.github.com``; the installer comes from GitHub's release
download hosts and is kept only if its size and SHA-256 match what the API lists for the file
(GitHub's ``digest`` field). Requests carry a generic User-Agent and nothing about the user.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from mcserver.application.app_updates import AppRelease, AppUpdateUnavailable
from mcserver.application.progress import CancelToken, ProgressReporter, Stage, report

USER_AGENT = "MCServer/2.0"
TIMEOUT_SECONDS = 20.0
LATEST_RELEASE = "https://api.github.com/repos/theloomik/MCServer/releases/latest"
ALLOWED_HOSTS = frozenset(
    {"api.github.com", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
)
_INSTALLER = re.compile(r"^MCServer-[0-9A-Za-z.\-]+-setup\.exe$")
_CHUNK = 256 * 1024
_MAX_JSON_BYTES = 2 * 1024 * 1024


def _checked(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise AppUpdateUnavailable(f"refusing to contact {parts.scheme}://{parts.hostname}")
    return url


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]  # noqa: ANN001
        """Follow redirects only to GitHub's hosts, over HTTPS."""
        _checked(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def release_from(data: Any) -> AppRelease:
    """Read the GitHub API answer for a release."""
    if not isinstance(data, dict) or not isinstance(data.get("tag_name"), str):
        raise AppUpdateUnavailable("GitHub sent an unexpected answer")
    html_url = data.get("html_url")
    page = html_url if isinstance(html_url, str) else ""
    for asset in data.get("assets") or ():
        name = asset.get("name") if isinstance(asset, dict) else None
        if not isinstance(name, str) or not _INSTALLER.match(name):
            continue
        digest = asset.get("digest")
        sha256 = (
            digest.removeprefix("sha256:").lower() if isinstance(digest, str) and digest.startswith("sha256:") else None
        )
        if sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", sha256):
            sha256 = None
        size = asset.get("size")
        url = asset.get("browser_download_url")
        return AppRelease(
            data["tag_name"].removeprefix("v"),
            page,
            name,
            url if isinstance(url, str) else None,
            size if isinstance(size, int) and not isinstance(size, bool) else None,
            sha256,
        )
    return AppRelease(data["tag_name"].removeprefix("v"), page)


class GitHubReleases:
    """``ReleaseSource`` for theloomik/MCServer; installers are saved in ``download_folder``."""

    def __init__(self, download_folder: Path, timeout: float = TIMEOUT_SECONDS) -> None:
        """Keep verified installers in ``download_folder``."""
        self._folder = download_folder
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_CheckedRedirects())

    def remove_old_installers(self) -> int:
        """Delete installers downloaded earlier (about 20 MB each); return how many went (2.1.3).

        Only MCServer's own ``MCServer-<version>-setup.exe`` files and unfinished downloads in its
        updates folder are touched. One still in use (an update that is installing) stays.
        """
        removed = 0
        try:
            entries = list(self._folder.iterdir())
        except OSError:
            return 0
        for entry in entries:
            name = entry.name.removesuffix(".partial")
            if not entry.is_file() or not _INSTALLER.match(name):
                continue
            try:
                entry.unlink()
            except OSError:
                continue
            removed += 1
        return removed

    def latest(self) -> AppRelease:
        """Return the latest published release."""
        request = urllib.request.Request(
            _checked(LATEST_RELEASE),
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
        )
        try:
            # A fixed https URL on api.github.com (checked above).
            with self._opener.open(request, timeout=self._timeout) as response:  # nosec B310
                body = response.read(_MAX_JSON_BYTES + 1)
        except AppUpdateUnavailable:
            raise
        except urllib.error.HTTPError as error:
            raise AppUpdateUnavailable(f"GitHub answered {error.code} {error.reason}") from error
        except (OSError, ValueError) as error:
            raise AppUpdateUnavailable(f"no connection ({error})") from error
        if len(body) > _MAX_JSON_BYTES:
            raise AppUpdateUnavailable("GitHub sent an oversized answer")
        try:
            return release_from(json.loads(body.decode("utf-8")))
        except ValueError as error:
            raise AppUpdateUnavailable("GitHub sent an unreadable answer") from error

    def download(self, release: AppRelease, progress: ProgressReporter | None, cancel: CancelToken | None) -> str:
        """Download the installer, check size and SHA-256, and return its path."""
        name, url, expected = release.installer_name, release.installer_url, release.sha256
        if not name or not url or not expected or not _INSTALLER.match(name):
            raise AppUpdateUnavailable("this release has no verifiable installer")
        self._folder.mkdir(parents=True, exist_ok=True)
        target = self._folder / name
        partial = target.with_name(name + ".partial")
        hasher = hashlib.sha256()
        done = 0
        request = urllib.request.Request(_checked(url), headers={"User-Agent": USER_AGENT})
        try:
            # https to GitHub's release hosts only (checked above and on every redirect).
            with self._opener.open(request, timeout=self._timeout) as response, partial.open("wb") as writer:  # nosec B310
                while chunk := response.read(_CHUNK):
                    if cancel is not None:
                        cancel.check()
                    writer.write(chunk)
                    hasher.update(chunk)
                    done += len(chunk)
                    report(progress, Stage.DOWNLOADING, done, release.size_bytes or done)
            if release.size_bytes is not None and done != release.size_bytes:
                raise AppUpdateUnavailable(f"expected {release.size_bytes} bytes but received {done}")
            if hasher.hexdigest() != expected:
                raise AppUpdateUnavailable("the installer does not match the checksum GitHub lists")
            os.replace(partial, target)
        except AppUpdateUnavailable:
            raise
        except urllib.error.HTTPError as error:
            raise AppUpdateUnavailable(f"GitHub answered {error.code} {error.reason}") from error
        except OSError as error:
            raise AppUpdateUnavailable(f"the installer could not be downloaded ({error})") from error
        finally:
            partial.unlink(missing_ok=True)  # only MCServer's own unfinished download
        return str(target)


__all__ = ["ALLOWED_HOSTS", "LATEST_RELEASE", "GitHubReleases", "release_from"]
