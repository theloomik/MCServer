"""Port forwarding on the home router through UPnP (Internet Gateway Device), with the standard library only.

Everything here stays on the local network: an SSDP search to the multicast group, then HTTP requests
to the router that answered. Router addresses outside the private address ranges are refused, proxies
are bypassed and redirects are not followed, so a misbehaving device cannot send MCServer elsewhere.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree  # nosec B405 (parsed only through _parse_xml, which refuses DTDs)

from mcserver.application.public_access import PortMappingError, Router

_logger = logging.getLogger(__name__)

SSDP_GROUP = ("239.255.255.250", 1900)
SEARCH_SECONDS = 2.5
HTTP_TIMEOUT_SECONDS = 4.0
MAX_RESPONSE_BYTES = 512 * 1024
SEARCH_TARGETS = (
    "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
    "urn:schemas-upnp-org:device:InternetGatewayDevice:2",
    "urn:schemas-upnp-org:service:WANIPConnection:1",
    "urn:schemas-upnp-org:service:WANIPConnection:2",
    "urn:schemas-upnp-org:service:WANPPPConnection:1",
)
SERVICE_TYPES = (
    "urn:schemas-upnp-org:service:WANIPConnection:2",
    "urn:schemas-upnp-org:service:WANIPConnection:1",
    "urn:schemas-upnp-org:service:WANPPPConnection:1",
)
"""Port-forwarding services in order of preference."""
NO_SUCH_ENTRY = 714
"""UPnP error: the port is not forwarded."""


@dataclass(frozen=True, slots=True)
class GatewayService:
    """The router's port-forwarding service."""

    control_url: str
    service_type: str
    name: str


def is_local_url(url: str) -> bool:
    """Return whether ``url`` is plain HTTP to a private or loopback IPv4 address (where routers live)."""
    parts = urlsplit(url)
    if parts.scheme != "http" or not parts.hostname:
        return False
    try:
        host = ipaddress.ip_address(parts.hostname)
    except ValueError:
        return False
    return host.version == 4 and (host.is_private or host.is_loopback) and not host.is_unspecified


def search_request(target: str) -> bytes:
    """Return the SSDP M-SEARCH datagram for ``target``."""
    return (
        "M-SEARCH * HTTP/1.1\r\n"
        f"HOST: {SSDP_GROUP[0]}:{SSDP_GROUP[1]}\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 2\r\n"
        f"ST: {target}\r\n\r\n"
    ).encode("ascii")


def parse_search_response(data: bytes) -> str | None:
    """Return the ``LOCATION`` header of an SSDP answer, or ``None``."""
    text = data.decode("latin-1", errors="replace")
    lines = text.split("\r\n") if "\r\n" in text else text.split("\n")
    if not lines or " 200 " not in f"{lines[0]} ":
        return None
    for line in lines[1:]:
        name, separator, value = line.partition(":")
        if separator and name.strip().lower() == "location":
            return value.strip() or None
    return None


def search_locations(lan_host: str, seconds: float = SEARCH_SECONDS) -> list[str]:
    """Send SSDP searches from ``lan_host`` and return the description URLs of answering routers."""
    locations: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        # Leave through the LAN interface (not a VPN or virtual adapter) and only hear answers there.
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(lan_host))
        sock.bind((lan_host, 0))
        for target in SEARCH_TARGETS:
            sock.sendto(search_request(target), SSDP_GROUP)
        deadline = time.monotonic() + seconds
        while (remaining := deadline - time.monotonic()) > 0:
            sock.settimeout(remaining)
            try:
                data, _sender = sock.recvfrom(4096)
            except OSError:  # the time is up (TimeoutError) or the socket failed
                break
            location = parse_search_response(data)
            if location and location not in locations:
                locations.append(location)
    return locations


def escape(text: str) -> str:
    """Return ``text`` safe inside an XML element or attribute."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _parse_xml(data: bytes) -> ElementTree.Element:
    """Parse a router's answer; refuse DTDs and entity declarations (entity-expansion attacks need them).

    Routers never send a DTD. Together with the size cap this gives the protection defusedxml
    would, without another dependency. Raises ``ElementTree.ParseError``.
    """
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ElementTree.ParseError("a DTD is not accepted")
    return ElementTree.fromstring(data)  # nosec B314 (no DTD, size capped: see above)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(element: ElementTree.Element, name: str) -> str:
    for child in element:
        if _local_name(child.tag) == name:
            return (child.text or "").strip()
    return ""


def parse_description(xml: bytes, location: str) -> GatewayService | None:
    """Return the preferred port-forwarding service in a device description, or ``None``."""
    try:
        root = _parse_xml(xml)
    except ElementTree.ParseError:
        return None
    base = location
    name = ""
    for element in root.iter():
        tag = _local_name(element.tag)
        if tag == "URLBase" and (element.text or "").strip():
            base = (element.text or "").strip()
        elif tag == "friendlyName" and not name:
            name = (element.text or "").strip()
    found: dict[str, str] = {}
    for element in root.iter():
        if _local_name(element.tag) != "service":
            continue
        service_type = _child_text(element, "serviceType")
        control = _child_text(element, "controlURL")
        if service_type in SERVICE_TYPES and control and service_type not in found:
            found[service_type] = urljoin(base, control)
    for service_type in SERVICE_TYPES:
        if service_type in found:
            return GatewayService(found[service_type], service_type, name or urlsplit(location).hostname or "router")
    return None


def _read_limited(response: object) -> bytes:
    data: bytes = response.read(MAX_RESPONSE_BYTES + 1)  # type: ignore[attr-defined]
    if len(data) > MAX_RESPONSE_BYTES:
        raise PortMappingError("the router sent an oversized answer")
    return data


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]  # noqa: ANN001
        """Never follow a redirect: a router has no reason to send one."""
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects())


def fetch(url: str, data: bytes | None = None, headers: dict[str, str] | None = None) -> bytes:
    """GET (or POST ``data`` to) a URL on the local network; raise ``PortMappingError``."""
    if not is_local_url(url):
        raise PortMappingError(f"refusing to contact {urlsplit(url).hostname!r} outside the local network")
    request = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        # The scheme and host were checked above: plain HTTP to a private address.
        with _OPENER.open(request, timeout=HTTP_TIMEOUT_SECONDS) as response:  # nosec B310
            return _read_limited(response)
    except urllib.error.HTTPError as error:
        body = b""
        try:
            body = _read_limited(error)
        except (OSError, PortMappingError):
            pass
        raise _soap_error(body, f"the router answered {error.code} {error.reason}") from error
    except (OSError, ValueError) as error:
        raise PortMappingError(f"the router did not answer ({error})") from error


def _soap_error(body: bytes, fallback: str) -> PortMappingError:
    try:
        root = _parse_xml(body)
    except ElementTree.ParseError:
        return PortMappingError(fallback)
    code_text = description = ""
    for element in root.iter():
        tag = _local_name(element.tag)
        if tag == "errorCode":
            code_text = (element.text or "").strip()
        elif tag == "errorDescription":
            description = (element.text or "").strip()
    code = int(code_text) if code_text.isdigit() else None
    return PortMappingError(description or fallback, code)


def soap_envelope(service_type: str, action: str, arguments: Sequence[tuple[str, str]]) -> bytes:
    """Return the SOAP request body for ``action``."""
    body = "".join(f"<{name}>{escape(value)}</{name}>" for name, value in arguments)
    return (
        '<?xml version="1.0"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        f'<s:Body><u:{action} xmlns:u="{escape(service_type)}">{body}</u:{action}></s:Body>'
        "</s:Envelope>"
    ).encode("utf-8")


def parse_soap_response(xml: bytes, action: str) -> dict[str, str]:
    """Return the output arguments of ``action``'s response."""
    try:
        root = _parse_xml(xml)
    except ElementTree.ParseError as error:
        raise PortMappingError("the router sent an unreadable answer") from error
    for element in root.iter():
        if _local_name(element.tag) == f"{action}Response":
            return {_local_name(child.tag): (child.text or "").strip() for child in element}
    raise PortMappingError(f"the router did not answer {action}")


Fetch = Callable[..., bytes]
Search = Callable[[str], list[str]]


class UpnpPortMapper:
    """``PortMapper`` for routers that speak UPnP IGD (most home routers, when UPnP is on)."""

    def __init__(self, search: Search = search_locations, fetch_url: Fetch = fetch) -> None:
        """Find routers with ``search`` and talk to them with ``fetch_url`` (replaceable in tests)."""
        self._search = search
        self._fetch = fetch_url

    def find_router(self, lan_host: str) -> Router | None:
        """Return the first answering router with a port-forwarding service, or ``None``."""
        try:
            locations = self._search(lan_host)
        except OSError:
            _logger.info("The UPnP search could not be sent.", exc_info=True)
            return None
        for location in locations:
            if not is_local_url(location):
                _logger.info("Ignoring a UPnP answer outside the local network: %s", location)
                continue
            try:
                service = parse_description(self._fetch(location), location)
            except PortMappingError:
                _logger.info("Could not read the UPnP description at %s.", location, exc_info=True)
                continue
            if service is not None and is_local_url(service.control_url):
                return Router(service.name, service)
        return None

    def external_address(self, router: Router) -> str | None:
        """Return the router's internet-side address, or ``None``."""
        result = self._call(router, "GetExternalIPAddress", ())
        return result.get("NewExternalIPAddress") or None

    def add_mapping(self, router: Router, port: int, lan_host: str, description: str) -> None:
        """Forward TCP ``port`` to ``lan_host:port`` with no lease time (MCServer removes it on exit)."""
        self._call(
            router,
            "AddPortMapping",
            (
                ("NewRemoteHost", ""),
                ("NewExternalPort", str(port)),
                ("NewProtocol", "TCP"),
                ("NewInternalPort", str(port)),
                ("NewInternalClient", lan_host),
                ("NewEnabled", "1"),
                ("NewPortMappingDescription", description),
                ("NewLeaseDuration", "0"),
            ),
        )

    def remove_mapping(self, router: Router, port: int) -> None:
        """Stop forwarding TCP ``port``; a port that is not forwarded is fine."""
        try:
            self._call(
                router,
                "DeletePortMapping",
                (("NewRemoteHost", ""), ("NewExternalPort", str(port)), ("NewProtocol", "TCP")),
            )
        except PortMappingError as error:
            if error.code != NO_SUCH_ENTRY:
                raise

    def mapping_target(self, router: Router, port: int) -> str | None:
        """Return the device TCP ``port`` is forwarded to, or ``None``."""
        try:
            result = self._call(
                router,
                "GetSpecificPortMappingEntry",
                (("NewRemoteHost", ""), ("NewExternalPort", str(port)), ("NewProtocol", "TCP")),
            )
        except PortMappingError as error:
            if error.code == NO_SUCH_ENTRY:
                return None
            raise
        return result.get("NewInternalClient") or None

    def _call(self, router: Router, action: str, arguments: Sequence[tuple[str, str]]) -> dict[str, str]:
        service = router.handle
        if not isinstance(service, GatewayService):
            raise PortMappingError("not a UPnP router")
        answer = self._fetch(
            service.control_url,
            soap_envelope(service.service_type, action, arguments),
            {
                "Content-Type": 'text/xml; charset="utf-8"',
                "SOAPAction": f'"{service.service_type}#{action}"',
            },
        )
        return parse_soap_response(answer, action)


__all__ = [
    "GatewayService",
    "UpnpPortMapper",
    "fetch",
    "is_local_url",
    "parse_description",
    "parse_search_response",
    "parse_soap_response",
    "search_locations",
    "soap_envelope",
]
