"""The check from the internet: only the two services, over HTTPS, with careful answers (no real requests)."""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any

import pytest

from mcserver.application.public_access import InternetCheckUnavailable
from mcserver.infrastructure.internet_check import USER_AGENT, WebInternetCheck


class FakeOpener:
    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.requests: list[tuple[str, str | None]] = []

    def open(self, request: Any, timeout: float) -> io.BytesIO:
        self.requests.append((request.full_url, request.get_header("User-agent")))
        answer = self.answers[request.full_url]
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer if isinstance(answer, bytes) else json.dumps(answer).encode())


def check(answers: dict[str, Any]) -> tuple[WebInternetCheck, FakeOpener]:
    checker = WebInternetCheck()
    opener = FakeOpener(answers)
    checker._opener = opener  # type: ignore[assignment]
    return checker, opener


def test_public_address_and_reachability_are_read() -> None:
    checker, opener = check(
        {
            "https://api.ipify.org?format=json": {"ip": "81.30.10.7"},
            "https://api.mcsrvstat.us/3/81.30.10.7:25599": {"online": True, "ip": "81.30.10.7"},
            "https://api.mcsrvstat.us/3/81.30.10.7:25600": {"online": False},
        }
    )
    assert checker.public_address() == "81.30.10.7"
    assert checker.is_reachable("81.30.10.7", 25599)
    assert not checker.is_reachable("81.30.10.7", 25600)
    assert all(agent == USER_AGENT for _url, agent in opener.requests)


@pytest.mark.parametrize(
    "answer",
    [
        {"ip": "192.168.1.5"},
        {"ip": ""},
        [],
        b"<html>",
        urllib.error.URLError("offline"),
        urllib.error.HTTPError("https://api.ipify.org", 503, "Busy", {}, None),  # type: ignore[arg-type]
    ],
)
def test_odd_answers_become_a_clear_failure(answer: Any) -> None:
    checker, _opener = check({"https://api.ipify.org?format=json": answer})
    with pytest.raises(InternetCheckUnavailable):
        checker.public_address()


def test_private_addresses_and_odd_status_answers_are_refused() -> None:
    checker, opener = check({"https://api.mcsrvstat.us/3/81.30.10.7:25599": {"debug": {}}})
    with pytest.raises(InternetCheckUnavailable):
        checker.is_reachable("192.168.1.20", 25599)
    with pytest.raises(InternetCheckUnavailable):
        checker.is_reachable("81.30.10.7", 0)
    assert opener.requests == []
    with pytest.raises(InternetCheckUnavailable):
        checker.is_reachable("81.30.10.7", 25599)
