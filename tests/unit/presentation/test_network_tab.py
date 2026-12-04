"""The Network tab: LAN address, opening and closing the port, the check, and the tunnel advice."""

from __future__ import annotations

from pytestqt.qtbot import QtBot
from test_m2_gui import SURVIVAL, Setup

from mcserver.application.public_access import PortMappingError, PublicAccess, Router
from mcserver.application.server_address import ServerAddress
from mcserver.application.server_events import EventKind, ServerEvent, ServerEvents
from mcserver.presentation.controllers.network import TUNNEL_URL
from mcserver.presentation.i18n import messages_for
from mcserver.presentation.i18n.catalog import load_catalog
from mcserver.presentation.views.network_view import NetworkView

MESSAGES = messages_for()
LAN = "192.168.1.20"


class Addresses:
    def address(self, _server_id: str) -> ServerAddress:
        return ServerAddress(LAN, 25599)


class Mapper:
    def __init__(self, router: bool = True, external: str = "93.184.216.34") -> None:
        self.router = Router("Test Router", None) if router else None
        self.external = external
        self.forwarded: set[int] = set()
        self.fail_remove = False

    def find_router(self, _lan_host: str) -> Router | None:
        return self.router

    def external_address(self, _router: Router) -> str:
        return self.external

    def add_mapping(self, _router: Router, port: int, _lan_host: str, _description: str) -> None:
        self.forwarded.add(port)

    def remove_mapping(self, _router: Router, port: int) -> None:
        if self.fail_remove:
            raise PortMappingError("the router went away")
        self.forwarded.discard(port)

    def mapping_target(self, _router: Router, _port: int) -> None:
        return None


class Internet:
    def __init__(self, reachable: bool) -> None:
        self.reachable = reachable

    def public_address(self) -> str:
        return "93.184.216.34"

    def is_reachable(self, _host: str, _port: int) -> bool:
        return self.reachable


class Choices:
    def __init__(self) -> None:
        self.open_on_start: dict[str, bool] = {}

    def load_open_on_start(self, server_id: str) -> bool:
        return self.open_on_start.get(server_id, False)

    def save_open_on_start(self, server_id: str, enabled: bool) -> None:
        self.open_on_start[server_id] = enabled


IPV6 = "2a02:2378:1000::5"


def network_setup(  # type: ignore[no-untyped-def]
    qtbot: QtBot,
    tmp_path,
    mapper: Mapper,
    internet: Internet | None = None,
    choices: Choices | None = None,
    ipv6: str | None = None,
    **extra,
) -> Setup:
    service = PublicAccess(Addresses(), lambda: LAN, mapper, internet, choices, lambda: ipv6)  # type: ignore[arg-type]
    setup = Setup(qtbot, tmp_path, SURVIVAL, public_access=service, **extra)
    setup.select(0)
    return setup


def view_of(setup: Setup) -> NetworkView:
    view = setup.window.network_view
    assert view is not None
    return view


def test_tab_shows_the_lan_address_and_hides_without_the_service(qtbot: QtBot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    setup = network_setup(qtbot, tmp_path / "a", Mapper())
    assert "network" in setup.dashboard.tab_keys
    view = view_of(setup)
    assert view.lan_label.text() == MESSAGES.text("network.lan.text", address=f"{LAN}:25599")
    assert not view.close_button.isVisibleTo(view) and view.open_button.isEnabled()
    assert not view.check_button.isVisibleTo(view)  # no check service configured

    plain = Setup(qtbot, tmp_path / "b", SURVIVAL)
    assert plain.window.network_view is None and "network" not in plain.dashboard.tab_keys


def test_open_then_close_the_port(qtbot: QtBot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    mapper = Mapper()
    setup = network_setup(qtbot, tmp_path, mapper)
    view = view_of(setup)
    controller = setup.window.network_controller

    view.open_button.click()
    assert controller.busy and view.working_label.isVisibleTo(view)
    qtbot.waitUntil(lambda: not controller.busy)
    assert mapper.forwarded == {25599}
    assert view.public_value.text() == "93.184.216.34:25599"
    assert view.close_button.isVisibleTo(view) and not view.open_button.isVisibleTo(view)
    assert view.status_banner.text.text() == MESSAGES.text(
        "network.status.open", port=25599, router="Test Router", address="93.184.216.34:25599"
    )
    assert not view.suggests_tunnel

    copied: list[str] = []
    view.copy_requested.connect(copied.append)
    view.copy_public_button.click()
    assert copied == ["93.184.216.34:25599"]

    view.close_button.click()
    qtbot.waitUntil(lambda: not controller.busy)
    assert mapper.forwarded == set()
    assert view.status_banner.text.text() == MESSAGES.text("network.status.closed", port=25599)
    assert view.open_button.isVisibleTo(view)


def test_closed_ports_recommend_the_tunnel(qtbot: QtBot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    setup = network_setup(qtbot, tmp_path / "a", Mapper(external="100.64.1.2"))
    view = view_of(setup)
    assert view.tunnel_button.objectName() == "secondaryButton"
    view.open_button.click()
    qtbot.waitUntil(lambda: not setup.window.network_controller.busy)
    assert view.suggests_tunnel and view.tunnel_button.objectName() == "primaryButton"
    assert view.open_button.objectName() == "secondaryButton"
    assert "100.64.1.2" in view.status_banner.text.text()

    opened: list[str] = []
    view.open_url_requested.connect(opened.append)
    view.tunnel_button.click()
    assert opened == [TUNNEL_URL]

    no_router = network_setup(qtbot, tmp_path / "b", Mapper(router=False))
    view = view_of(no_router)
    view.open_button.click()
    qtbot.waitUntil(lambda: not no_router.window.network_controller.busy)
    assert view.status_banner.text.text() == MESSAGES.text("network.status.no_router")
    assert view.suggests_tunnel


def test_check_needs_a_running_server_and_reports_the_answer(qtbot: QtBot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    setup = network_setup(qtbot, tmp_path, Mapper(), Internet(reachable=False))
    view = view_of(setup)
    controller = setup.window.network_controller
    assert view.check_button.isVisibleTo(view) and not view.check_button.isEnabled()
    assert view.check_hint.text() == MESSAGES.text("network.check.start_first")

    controller.set_active_server(SURVIVAL.server_id)
    assert view.check_button.isEnabled()
    view.check_button.click()
    qtbot.waitUntil(lambda: not controller.busy)
    assert view.status_banner.text.text() == MESSAGES.text("network.reach.no", address="93.184.216.34:25599")
    assert view.suggests_tunnel


def test_a_router_failure_is_shown_and_the_port_stays_open(qtbot: QtBot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    mapper = Mapper()
    setup = network_setup(qtbot, tmp_path, mapper)
    view = view_of(setup)
    controller = setup.window.network_controller
    view.open_button.click()
    qtbot.waitUntil(lambda: not controller.busy)

    mapper.fail_remove = True
    view.close_button.click()
    qtbot.waitUntil(lambda: not controller.busy)
    assert view.status_banner.text.text() == MESSAGES.text("errors.port_mapping_failed", reason="the router went away")
    assert view.close_button.isVisibleTo(view)


def test_open_on_start_is_stored_and_opens_the_port_when_the_server_starts(qtbot: QtBot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    mapper, choices, events = Mapper(), Choices(), ServerEvents()
    setup = network_setup(qtbot, tmp_path, mapper, choices=choices, server_events=events)
    view = view_of(setup)
    controller = setup.window.network_controller
    assert view.open_on_start_check.isVisibleTo(view) and not view.open_on_start_check.isChecked()

    events.publish(ServerEvent(EventKind.STARTED, SURVIVAL.server_id))  # off: nothing happens
    qtbot.wait(50)
    assert mapper.forwarded == set()

    view.open_on_start_check.click()  # stopped: only remembered
    assert choices.open_on_start == {SURVIVAL.server_id: True} and not controller.busy
    events.publish(ServerEvent(EventKind.STARTED, SURVIVAL.server_id))
    qtbot.waitUntil(lambda: mapper.forwarded == {25599})
    qtbot.waitUntil(lambda: not controller.busy)
    assert view.close_button.isVisibleTo(view)

    view.close_button.click()
    qtbot.waitUntil(lambda: not controller.busy)
    view.open_on_start_check.click()
    assert choices.open_on_start == {SURVIVAL.server_id: False}
    controller.set_active_server(SURVIVAL.server_id)
    view.open_on_start_check.click()  # running: opens now
    qtbot.waitUntil(lambda: mapper.forwarded == {25599})


def test_ipv6_is_shown_only_when_this_pc_has_a_public_address(qtbot: QtBot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    setup = network_setup(qtbot, tmp_path / "a", Mapper(), ipv6=IPV6)
    view = view_of(setup)
    assert view.ipv6_value.isVisibleTo(view) and view.ipv6_value.text() == f"[{IPV6}]:25599"
    copied: list[str] = []
    view.copy_requested.connect(copied.append)
    view.copy_ipv6_button.click()
    assert copied == [f"[{IPV6}]:25599"]

    for address in (None, "fd00::5", "fe80::1"):
        other = network_setup(
            qtbot, tmp_path / str(len(copied)) / str(address).replace(":", "_"), Mapper(), ipv6=address
        )
        other_view = view_of(other)
        assert not other_view.ipv6_caption.isVisibleTo(other_view) and not other_view.ipv6_value.isVisibleTo(other_view)
    plain = network_setup(qtbot, tmp_path / "plain", Mapper())
    assert not view_of(plain).open_on_start_check.isVisibleTo(view_of(plain))  # no settings store


def test_every_network_text_exists_in_both_languages() -> None:
    english = load_catalog("en")
    keys = [key for key in english if key.startswith("network.")] + ["tabs.network"]
    assert len(keys) > 25
    ukrainian = load_catalog("uk")
    assert [key for key in keys if key not in ukrainian] == []
