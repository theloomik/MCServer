"""UPnP port forwarding against a fake router on 127.0.0.1 (no real network is touched)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

import pytest

from mcserver.application.public_access import PortMappingError
from mcserver.infrastructure import upnp
from mcserver.infrastructure.upnp import (
    GatewayService,
    UpnpPortMapper,
    is_local_url,
    parse_description,
    parse_search_response,
    soap_envelope,
)

IP_SERVICE = "urn:schemas-upnp-org:service:WANIPConnection:1"
DESCRIPTION = f"""<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
  <device>
    <deviceType>urn:schemas-upnp-org:device:InternetGatewayDevice:1</deviceType>
    <friendlyName>Test Router</friendlyName>
    <deviceList><device><deviceList><device>
      <serviceList>
        <service>
          <serviceType>urn:schemas-upnp-org:service:WANCommonInterfaceConfig:1</serviceType>
          <controlURL>/common</controlURL>
        </service>
        <service>
          <serviceType>{IP_SERVICE}</serviceType>
          <controlURL>/ctl/IPConn</controlURL>
        </service>
      </serviceList>
    </device></deviceList></device></deviceList>
  </device>
</root>"""


def soap_fault(code: int, description: str) -> bytes:
    return (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><s:Fault>'
        '<detail><UPnPError xmlns="urn:schemas-upnp-org:control-1-0">'
        f"<errorCode>{code}</errorCode><errorDescription>{escape(description)}</errorDescription>"
        "</UPnPError></detail></s:Fault></s:Body></s:Envelope>"
    ).encode()


def soap_answer(action: str, values: dict[str, str]) -> bytes:
    body = "".join(f"<{name}>{escape(value)}</{name}>" for name, value in values.items())
    return (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        f'<u:{action}Response xmlns:u="{IP_SERVICE}">{body}</u:{action}Response>'
        "</s:Body></s:Envelope>"
    ).encode()


class FakeRouter:
    def __init__(self) -> None:
        self.mappings: dict[int, str] = {}
        self.actions: list[str] = []
        self.soap_actions: list[str] = []
        self.external = "93.184.216.34"

    def handle(self, action: str, body: str) -> tuple[int, bytes]:
        self.actions.append(action)

        def value(name: str) -> str:
            start = body.index(f"<{name}>") + len(name) + 2
            return body[start : body.index(f"</{name}>")]

        if action == "GetExternalIPAddress":
            return 200, soap_answer(action, {"NewExternalIPAddress": self.external})
        port = int(value("NewExternalPort"))
        if action == "AddPortMapping":
            client = value("NewInternalClient")
            if port in self.mappings and self.mappings[port] != client:
                return 500, soap_fault(718, "ConflictInMappingEntry")
            self.mappings[port] = client
            return 200, soap_answer(action, {})
        if action == "DeletePortMapping":
            if port not in self.mappings:
                return 500, soap_fault(714, "NoSuchEntryInArray")
            del self.mappings[port]
            return 200, soap_answer(action, {})
        if action == "GetSpecificPortMappingEntry":
            if port not in self.mappings:
                return 500, soap_fault(714, "NoSuchEntryInArray")
            return 200, soap_answer(action, {"NewInternalClient": self.mappings[port], "NewInternalPort": str(port)})
        return 500, soap_fault(401, "Invalid Action")


@pytest.fixture
def router() -> Iterator[tuple[FakeRouter, str]]:
    fake = FakeRouter()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: object) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802 (http.server API)
            self._reply(200, DESCRIPTION.encode())

        def do_POST(self) -> None:  # noqa: N802 (http.server API)
            soap_action = self.headers.get("SOAPAction", "")
            fake.soap_actions.append(soap_action)
            body = self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode()
            status, answer = fake.handle(soap_action.strip('"').split("#")[-1], body)
            self._reply(status, answer)

        def _reply(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/xml")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield fake, f"http://127.0.0.1:{server.server_address[1]}/rootDesc.xml"
    finally:
        server.shutdown()
        server.server_close()


def test_the_whole_conversation_with_a_router(router: tuple[FakeRouter, str]) -> None:
    fake, location = router
    mapper = UpnpPortMapper(search=lambda _lan: ["http://8.8.8.8/evil.xml", location])

    found = mapper.find_router("192.168.1.20")
    assert found is not None and found.name == "Test Router"
    assert mapper.external_address(found) == "93.184.216.34"

    mapper.add_mapping(found, 25599, "192.168.1.20", "MCServer 25599")
    assert fake.mappings == {25599: "192.168.1.20"}
    assert fake.soap_actions[-1] == f'"{IP_SERVICE}#AddPortMapping"'
    assert mapper.mapping_target(found, 25599) == "192.168.1.20"

    mapper.remove_mapping(found, 25599)
    mapper.remove_mapping(found, 25599)  # already gone (714): fine
    assert fake.mappings == {}
    assert mapper.mapping_target(found, 25599) is None


def test_router_errors_carry_the_upnp_code(router: tuple[FakeRouter, str]) -> None:
    fake, location = router
    fake.mappings[25599] = "192.168.1.99"
    mapper = UpnpPortMapper(search=lambda _lan: [location])
    found = mapper.find_router("192.168.1.20")
    assert found is not None

    with pytest.raises(PortMappingError) as raised:
        mapper.add_mapping(found, 25599, "192.168.1.20", "MCServer 25599")
    assert raised.value.code == 718 and raised.value.reason == "ConflictInMappingEntry"


def test_no_router_when_nothing_answers_or_the_search_fails() -> None:
    assert UpnpPortMapper(search=lambda _lan: []).find_router("192.168.1.20") is None

    def broken(_lan: str) -> list[str]:
        raise OSError("no multicast")

    assert UpnpPortMapper(search=broken).find_router("192.168.1.20") is None
    unreachable = UpnpPortMapper(search=lambda _lan: ["http://127.0.0.1:9/rootDesc.xml"])
    assert unreachable.find_router("192.168.1.20") is None


def test_only_plain_http_to_private_addresses_is_contacted() -> None:
    assert is_local_url("http://192.168.1.1:5000/rootDesc.xml")
    assert is_local_url("http://10.0.0.138/desc")
    assert is_local_url("http://127.0.0.1:8080/x")
    assert not is_local_url("https://192.168.1.1/x")
    assert not is_local_url("http://8.8.8.8/x")
    assert not is_local_url("http://router.local/x")
    assert not is_local_url("file:///C:/Windows")
    with pytest.raises(PortMappingError):
        upnp.fetch("http://example.com/")


def test_search_answers_are_read() -> None:
    answer = (
        b"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=120\r\n"
        b"Location: http://192.168.1.1:1900/igd.xml\r\nST: upnp:rootdevice\r\n\r\n"
    )
    assert parse_search_response(answer) == "http://192.168.1.1:1900/igd.xml"
    assert parse_search_response(b"NOTIFY * HTTP/1.1\r\nLOCATION: http://x/\r\n\r\n") is None
    assert parse_search_response(b"HTTP/1.1 200 OK\r\nST: x\r\n\r\n") is None
    assert b"ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1" in upnp.search_request(upnp.SEARCH_TARGETS[0])


def test_descriptions_pick_the_best_service_and_respect_url_base() -> None:
    service = parse_description(DESCRIPTION.encode(), "http://192.168.1.1:5000/rootDesc.xml")
    assert service == GatewayService("http://192.168.1.1:5000/ctl/IPConn", IP_SERVICE, "Test Router")

    with_base = DESCRIPTION.replace("<device>", "<URLBase>http://192.168.1.1:49000/</URLBase><device>", 1)
    based = parse_description(with_base.encode(), "http://192.168.1.1:5000/rootDesc.xml")
    assert based is not None and based.control_url == "http://192.168.1.1:49000/ctl/IPConn"

    ppp_only = DESCRIPTION.replace(IP_SERVICE, "urn:schemas-upnp-org:service:WANPPPConnection:1")
    ppp = parse_description(ppp_only.encode(), "http://192.168.1.1/d.xml")
    assert ppp is not None and ppp.service_type.endswith("WANPPPConnection:1")

    assert parse_description(b"<root/>", "http://192.168.1.1/") is None
    assert parse_description(b"not xml", "http://192.168.1.1/") is None


def test_soap_arguments_are_escaped() -> None:
    body = soap_envelope(IP_SERVICE, "AddPortMapping", (("NewPortMappingDescription", "<a&b>"),)).decode()
    assert "<NewPortMappingDescription>&lt;a&amp;b&gt;</NewPortMappingDescription>" in body
    assert f'<u:AddPortMapping xmlns:u="{IP_SERVICE}">' in body


def test_answers_with_a_dtd_are_refused() -> None:
    bomb = (
        b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
        b"<root><friendlyName>&b;</friendlyName></root>"
    )
    assert parse_description(bomb, "http://192.168.1.1/") is None
    with pytest.raises(PortMappingError):
        upnp.parse_soap_response(bomb, "GetExternalIPAddress")
