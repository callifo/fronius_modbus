"""A Datamanager's web interface, as far as the dump of issue 110 shows it."""

import copy
import hashlib
import json
from typing import Any

import requests
from requests.utils import parse_dict_header

HOST = "192.0.2.10"
REALM = "Webinterface area"
PASSWORD = "secret"
CHALLENGE = 'Digest realm="Webinterface area", nonce="{nonce}", qop="auth"'
# Fronius' web interfaces may send the challenge in a header of their own, so
# that a browser shows no login box of its own; the dump does not say which.
CHALLENGE_HEADERS = ("WWW-Authenticate", "X-WWW-Authenticate")

POWER_LIMITS = {
    "exportLimits": {
        "activePower": {
            "hardLimit": {"enabled": False, "powerLimit": 0},
            "mode": "entireSystem",
            "softLimit": {"enabled": True, "powerLimit": 14500},
        },
        "failSafeModeEnabled": True,
    },
    "visualization": {
        "exportLimits": {
            "activePower": {
                "displayModeHardLimit": "absolute",
                "displayModeSoftLimit": "absolute",
            }
        },
        "wattPeakReferenceValue": 18200,
    },
}


def answer_body(power_limits: Any, code: Any = 0) -> dict[str, Any]:
    """An answer of the page, as its interface reads it."""
    return {
        "Body": {"Data": {"powerLimits": power_limits}},
        "Head": {"Status": {"Code": code, "ErrorDetail": {"Nodes": []}}},
    }


def md5(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


class FakeDatamanager:
    """Answers the digest as RFC 7616 describes it, for one user and password."""

    def __init__(self) -> None:
        self.challenge = CHALLENGE
        self.challenge_header = CHALLENGE_HEADERS[0]
        self.password = PASSWORD
        self.body: Any = answer_body(copy.deepcopy(POWER_LIMITS))
        self.status = 200
        self.calls: list[tuple[str, str]] = []
        self.logins: list[dict[str, str]] = []
        self.same_nonce = False
        # What a request without a login gets instead of the challenge.
        self.unsigned_status: int | None = None
        # What a write does: the body it sent, and the answer to it.
        self.written: list[Any] = []
        self.takes_writes = True
        self.write_answer: Any = {"Body": {}, "Head": {"Status": {"Code": 0}}}
        self.write_status = 200
        self.lost_after_write = False
        # Values sent before the login was answered; the device drops such a
        # connection when asked to, so the next request on it fails.
        self.unsigned_bodies = 0
        self.drops_unsigned_bodies = False
        # A page that answers a read without asking for the login.
        self.open_reads = False
        self._dropped = False
        self._asked = 0

    def _accepts(self, request: requests.PreparedRequest, header: str) -> bool:
        login = parse_dict_header(header.removeprefix("Digest "))
        self.logins.append(login)
        secret = md5(f"service:{REALM}:{self.password}")
        target = md5(f"{request.method}:{request.path_url}")
        signed = ":".join(
            [secret, login["nonce"], login["nc"], login["cnonce"], login["qop"], target]
        )
        return (login["username"], login["uri"], login["response"]) == (
            "service",
            request.path_url,
            md5(signed),
        )

    def _write(self, request: requests.PreparedRequest) -> tuple[int, Any]:
        sent = json.loads(request.body)
        self.written.append(sent)
        if self.takes_writes:
            self.body["Body"]["Data"] = copy.deepcopy(sent)
        if self.lost_after_write:
            raise requests.ConnectionError
        return self.write_status, self.write_answer

    def send(self, adapter, request, **_options) -> requests.Response:
        self.calls.append((request.method, request.path_url))
        if self._dropped:
            self._dropped = False
            raise requests.ConnectionError
        response = requests.Response()
        response.request, response.connection = request, adapter
        response.url, response.encoding = request.url, "utf-8"
        header = request.headers.get("Authorization")
        if header is not None and self._accepts(request, header):
            response.status_code = self.status
            body = self.body
            if request.method == "POST":
                response.status_code, body = self._write(request)
            text = body if isinstance(body, str) else json.dumps(body)
            response._content = text.encode()
            return response
        if self.open_reads and request.method == "GET" and header is None:
            response.status_code = self.status
            response._content = json.dumps(self.body).encode()
            return response
        if request.body and header is None:
            self.unsigned_bodies += 1
            self._dropped = self.drops_unsigned_bodies
        if self.unsigned_status is not None:
            response.status_code = self.unsigned_status
            response._content = b"<html>refused</html>"
            return response
        self._asked += 1
        nonce = "1" if self.same_nonce else str(self._asked)
        response.status_code = 401
        response._content = b"<html>401</html>"
        if self.challenge:
            response.headers[self.challenge_header] = self.challenge.format(nonce=nonce)
        return response


def serve_datamanager(
    monkeypatch, challenge_header: str = CHALLENGE_HEADERS[0]
) -> FakeDatamanager:
    """Answer every request of the test as this device."""
    fake = FakeDatamanager()
    fake.challenge_header = challenge_header

    def _send(adapter, request, **options):
        return fake.send(adapter, request, **options)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", _send)
    return fake


def minted() -> dict[str, str]:
    """The token the right password leaves."""
    return {"realm": REALM, "token": md5(f"service:{REALM}:{PASSWORD}")}
