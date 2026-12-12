"""One MCServer per user: a second start shows the running window (2.1.3)."""

from __future__ import annotations

import uuid
from concurrent.futures import Future, ThreadPoolExecutor

from pytestqt.qtbot import QtBot

from mcserver.presentation.adapters.single_instance import SingleInstance, hand_over, instance_name


def _name() -> str:
    return "MCServer.test." + uuid.uuid4().hex


def _second_start(qtbot: QtBot, name: str, show: bool = True) -> bool:
    """Run ``hand_over`` as another process would: away from this thread, whose loop serves the first copy."""
    with ThreadPoolExecutor(1) as pool:
        result: Future[bool] = pool.submit(hand_over, name, show)
        qtbot.waitUntil(result.done, timeout=5000)
        return result.result()


def test_each_user_gets_an_own_name() -> None:
    assert instance_name("alex") == instance_name("ALEX")
    assert instance_name("alex") != instance_name("sam")
    assert instance_name().startswith("MCServer.2.Instance.")


def test_without_a_running_copy_nobody_answers() -> None:
    assert hand_over(_name(), wait_ms=200) is False


def test_a_second_start_asks_the_running_copy_to_show_itself(qtbot: QtBot) -> None:
    name = _name()
    running = SingleInstance(name)
    assert running.listen()
    shown: list[bool] = []
    running.show_requested.connect(lambda: shown.append(True))
    try:
        assert _second_start(qtbot, name) is True
        qtbot.waitUntil(lambda: shown == [True])
    finally:
        running.close()


def test_a_start_with_windows_while_mcserver_runs_changes_nothing(qtbot: QtBot) -> None:
    name = _name()
    running = SingleInstance(name)
    assert running.listen()
    shown: list[bool] = []
    running.show_requested.connect(lambda: shown.append(True))
    try:
        assert _second_start(qtbot, name, show=False) is True
        qtbot.wait(200)
        assert shown == []
    finally:
        running.close()
