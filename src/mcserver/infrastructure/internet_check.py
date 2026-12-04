"""Look at this network from the internet: the public address and whether a Minecraft server answers there.

Used only when the user presses *Check from the internet*. Two public services are asked over HTTPS:
api.ipify.org returns the public address the request came from, and api.mcsrvstat.us tries to
connect to ``address:port`` as a Minecraft client would. They learn the public address and port, and
nothing else: the requests carry a generic User-Agent and no information about the user or servers.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from mcserver.application.public_access import InternetCheckUnavailable
from mcserver.domain.network_access import WanAddressKind, classify_wan_address

USER_AGENT = "MCServer/2.0"
TIMEOUT_SECONDS = 15.0
MAX_RESPONSE_BYTES = 256 * 1024
PUBLIC_ADDRESS_URL = "https://api.ipify.org?format=json"
STATUS_URL = "https://api.mcsrvstat.us/3/{host}:{port}"
ALLOWED_HOSTS = frozenset({"api.ipify.org", "api.mcsrvstat.us"})


def _checked(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise InternetCheckUnavailable(f"refusing to contact {parts.scheme}://{parts.hostname}")
    return url


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]  # noqa: ANN001
        """Follow a redirect only to the two check services, over HTTPS."""
        _checked(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class WebInternetCheck:
    """``InternetCheck`` backed by api.ipify.org and api.mcsrvstat.us."""

    def __init__(self, timeout: float = TIMEOUT_SECONDS) -> None:
        """Wait ``timeout`` seconds for each answer."""
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_CheckedRedirects())

    def public_address(self) -> str:
        """Return this network's public IPv4 address."""
        address = str(self._get_json(PUBLIC_ADDRESS_URL).get("ip", "")).strip()
        if classify_wan_address(address) is not WanAddressKind.PUBLIC:
            raise InternetCheckUnavailable(f"unexpected public address {address!r}")
        return address

    def is_reachable(self, host: str, port: int) -> bool:
        """Return whether a Minecraft server answers at ``host:port`` (the service caches answers for a minute)."""
        if classify_wan_address(host) is not WanAddressKind.PUBLIC or not 0 < port < 65536:
            raise InternetCheckUnavailable(f"not a public address: {host}:{port}")
        answer = self._get_json(STATUS_URL.format(host=host, port=port))
        online = answer.get("online")
        if not isinstance(online, bool):
            raise InternetCheckUnavailable("the check service sent an unexpected answer")
        return online

    def _get_json(self, url: str) -> dict[str, Any]:
        request = urllib.request.Request(
            _checked(url), headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
        )
        try:
            # The scheme and host were checked above: HTTPS to one of the two check services.
            with self._opener.open(request, timeout=self._timeout) as response:  # nosec B310
                data = response.read(MAX_RESPONSE_BYTES + 1)
        except InternetCheckUnavailable:
            raise
        except urllib.error.HTTPError as error:
            raise InternetCheckUnavailable(f"the service answered {error.code} {error.reason}") from error
        except (OSError, ValueError) as error:  # URLError is an OSError
            raise InternetCheckUnavailable(f"no connection ({error})") from error
        if len(data) > MAX_RESPONSE_BYTES:
            raise InternetCheckUnavailable("the service sent an oversized answer")
        try:
            decoded = json.loads(data.decode("utf-8"))
        except ValueError as error:
            raise InternetCheckUnavailable("the service sent an unreadable answer") from error
        if not isinstance(decoded, dict):
            raise InternetCheckUnavailable("the service sent an unexpected answer")
        return decoded


__all__ = ["WebInternetCheck"]
