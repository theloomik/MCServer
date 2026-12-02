"""Look up a player's UUID at Mojang (players).

Asked only when a player is added to a list of a stopped online-mode server: the request
carries the player name the user typed and a generic User-Agent, over HTTPS to api.mojang.com.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from urllib.parse import quote

from mcserver.application.players import PlayerLookupUnavailable
from mcserver.domain.players import dashed_uuid, validate_player_name

USER_AGENT = "MCServer/2.0"
TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 64 * 1024
PROFILE_URL = "https://api.mojang.com/users/profiles/minecraft/{name}"


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]  # noqa: ANN001
        """Mojang's profile API does not redirect; refuse to follow anywhere else."""
        return None


class MojangProfiles:
    """``ProfileLookup`` backed by Mojang's public profile API."""

    def __init__(self, timeout: float = TIMEOUT_SECONDS) -> None:
        """Wait ``timeout`` seconds for an answer."""
        self._timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirects())

    def uuid_for(self, name: str) -> tuple[str, str] | None:
        """Return the dashed UUID and spelling of ``name``, ``None`` when there is no such account."""
        name = validate_player_name(name)
        if name.startswith("."):
            return None  # a Bedrock (Geyser) name has no Java account
        request = urllib.request.Request(
            PROFILE_URL.format(name=quote(name)), headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
        )
        try:
            # A fixed https URL to api.mojang.com; the name was validated (letters, digits, underscore).
            with self._opener.open(request, timeout=self._timeout) as response:  # nosec B310
                status = response.status
                data = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as error:
            if error.code in (204, 404):
                return None
            raise PlayerLookupUnavailable(f"Mojang answered {error.code} {error.reason}") from error
        except (OSError, ValueError) as error:
            raise PlayerLookupUnavailable(f"no connection ({error})") from error
        if status == 204 or not data.strip():
            return None
        if len(data) > MAX_RESPONSE_BYTES:
            raise PlayerLookupUnavailable("Mojang sent an oversized answer")
        try:
            decoded = json.loads(data.decode("utf-8"))
            return dashed_uuid(str(decoded["id"])), str(decoded.get("name") or name)
        except (ValueError, KeyError, TypeError) as error:
            raise PlayerLookupUnavailable("Mojang sent an unexpected answer") from error


__all__ = ["MojangProfiles"]
