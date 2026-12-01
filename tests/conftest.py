"""Shared fixtures: the captured inverter replayed into the in-memory Modbus backend."""

from collections.abc import Generator, Iterator
import json
import pathlib
import sys
from typing import Any

from modbus_connection import GatewayTargetError
from modbus_connection.mock import MockModbusConnection
import pytest
import requests

from custom_components.fronius_modbus import datamanager, froniuswebclient
from custom_components.fronius_modbus.datamanager import DeviceFamily
from homeassistant.config_entries import ConfigEntries, ConfigEntry, ConfigEntryState

from .deprecations import REPORTS, assert_listening, import_every_module
from .durations import SLOW_TEST_SECONDS, over_budget

# Summed per test across setup, call and teardown, and read at the end of the
# session. A dict at module level because that is what a pytest hook has: the
# hooks are functions, not a fixture with somewhere to keep state.
_durations: dict = {}


def pytest_addoption(parser):
    parser.addoption(
        "--slow-test-seconds",
        type=float,
        default=SLOW_TEST_SECONDS,
        help=(
            "fail the session if a single test takes longer than this "
            "(0 makes every test late, which is how the check is tested)"
        ),
    )


def pytest_runtest_logreport(report):
    """Add up what one test costs, fixtures included."""
    _durations[report.nodeid] = _durations.get(report.nodeid, 0.0) + report.duration


def pytest_sessionfinish(session: pytest.Session) -> None:
    """Turn a run red on what no single test could see."""
    _no_report_after_the_last_test(session)
    _no_test_over_budget(session)


def _no_report_after_the_last_test(session: pytest.Session) -> None:
    """Fail the run on a Home Assistant report no test was there to see.

    Reports after the last test's own check, such as from a session
    fixture torn down with it, and deprecated constants in modules the
    selected tests never imported, or that do not import at all. A run that
    already failed is only told: its exit status says more about what went
    wrong, and nothing is imported over a collection error. Under xdist,
    only the controller's own imports count here.
    """
    would_pass = session.exitstatus in (
        pytest.ExitCode.OK,
        pytest.ExitCode.NO_TESTS_COLLECTED,
    )
    problems = []
    if would_pass:
        try:
            import_every_module()
        except Exception as error:
            problems.append(f"importing the integration failed: {error!r}")
    problems += [record.getMessage() for record in REPORTS.take()]
    for problem in problems:
        sys.stderr.write(f"Home Assistant reported after the last test: {problem}\n")
    if problems and would_pass:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def _no_test_over_budget(session: pytest.Session) -> None:
    """Turn a green run red when a test ran far longer than it should.

    Only a green one: a failing suite has more urgent news, and a test that is
    slow *because* it failed is not the subject here.
    """
    if session.exitstatus != pytest.ExitCode.OK:
        return

    late = over_budget(_durations, session.config.getoption("--slow-test-seconds"))
    if not late:
        return

    listed = "\n  ".join(f"{seconds:7.2f}s {node_id}" for node_id, seconds in late)
    print(
        f"\nSLOWER THAN THE BUDGET ALLOWS:\n  {listed}\n\n"
        "A test in the minutes is nearly always a wait that was meant to be "
        "shortened and no longer is - check what the test patches against "
        "where the production code now reads it. If the time is genuinely "
        "warranted, raise SLOW_TEST_SECONDS in tests/durations.py and say "
        "in the commit why."
    )
    session.exitstatus = pytest.ExitCode.TESTS_FAILED


FIXTURES = pathlib.Path(__file__).with_name("fixtures")
INVERTER_UNIT_ID = 1
METER_UNIT_ID = 200
DATAMANAGER_METER_UNIT_IDS = range(240, 245)
# The bound of a number the inverter itself does not cap; tests keep their own
# value, as one taken from the code would pass if the code went back to WMax.
NO_INVERTER_CAP_W = 1_000_000


class SteppingClock:
    """A monotonic clock that moves `step` seconds on every reading."""

    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def monotonic(self) -> float:
        self.now += self.step
        return self.now


def load_fixture(name: str) -> dict[int, dict[str, dict[int, int]]]:
    """A captured device as {unit_id: {"holding": {address: word}}}."""
    raw = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return {
        int(unit_id): {
            space: {int(a): v for a, v in words.items()}
            for space, words in spaces.items()
        }
        for unit_id, spaces in raw.items()
    }


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """A configuration folder of the test's own.

    pytest-homeassistant defaults to tests/testing_config, inside the
    repository, and Home Assistant writes into it.
    """
    return hass_tmp_config_dir


@pytest.fixture
def symo_gen24() -> dict:
    return load_fixture("symo_gen24_fw1386.json")


@pytest.fixture
def connection(symo_gen24) -> MockModbusConnection:
    """A Symo GEN24 10.0 with one Smart Meter on unit 200, in memory."""
    connection = MockModbusConnection()
    for unit_id, spaces in symo_gen24.items():
        connection.for_unit(unit_id).load_raw(spaces)
    return connection


@pytest.fixture
def inverter_unit(connection):
    return connection.for_unit(INVERTER_UNIT_ID)


@pytest.fixture
def meter_unit(connection):
    return connection.for_unit(METER_UNIT_ID)


CORE_CONNECTION = "homeassistant.components.modbus.connection.ModbusConnection"


@pytest.fixture(autouse=True)
def _no_real_inverter(monkeypatch):
    """Fail loudly instead of dialling out when a test forgets the mock_modbus fixture."""

    def _refuse(params, **_kwargs):
        raise AssertionError(
            "a test reached a real Modbus device - use the mock_modbus fixture"
        )

    monkeypatch.setattr(CORE_CONNECTION, _refuse)


@pytest.fixture(autouse=True)
def _no_datamanager_answers(monkeypatch):
    """Let no test ask a real device; without an answer nothing changes."""
    monkeypatch.setattr(datamanager, "identify", lambda host: DeviceFamily.UNKNOWN)
    monkeypatch.setattr(datamanager, "read_site", lambda host: None)
    monkeypatch.setattr(datamanager, "read_inverter_units", lambda host: ())


class SharedMockModbus:
    """Stands in for the core modbus integration's connection factory, seeding every unit from the fixture."""

    def __init__(self, fixture: dict) -> None:
        self.params_seen: list = []
        self.connections: list[MockModbusConnection] = []
        self._fixture = fixture
        self._request_failures: dict[int, Exception | None] = {}
        self._read_failures: dict[tuple[int, int], Exception | None] = {}

    def __call__(self, params, **_kwargs) -> MockModbusConnection:
        self.params_seen.append(params)
        connection = MockModbusConnection()
        for unit_id, spaces in self._fixture.items():
            connection.for_unit(unit_id).load_raw(spaces)
        for unit_id, error in self._request_failures.items():
            connection.for_unit(unit_id).fail_requests(error)
        for (unit_id, address), error in self._read_failures.items():
            connection.for_unit(unit_id).fail_read(address, error)
        self.connections.append(connection)
        return connection

    def add_unit(self, unit_id: int, like: int) -> None:
        """Serve another unit id from an existing unit's captured registers."""
        self._fixture[unit_id] = self._fixture[like]

    def unit(self, unit_id: int):
        """The unit on the connection the integration is currently holding."""
        return self.connections[-1].for_unit(unit_id)

    @property
    def connected(self) -> bool:
        """Whether the current connection is up."""
        return bool(self.connections) and self.connections[-1].connected

    def fail_read(self, unit_id: int, address: int, error: Exception | None) -> None:
        """Make one register block unreadable, on the current connection and every later one."""
        self._read_failures[(unit_id, address)] = error
        for connection in self.connections:
            connection.for_unit(unit_id).fail_read(address, error)

    def fail_requests(self, unit_id: int, error: Exception | None) -> None:
        """Make a unit stop answering, on the current connection and every later one."""
        self._request_failures[unit_id] = error
        for connection in self.connections:
            connection.for_unit(unit_id).fail_requests(error)


@pytest.fixture
def mock_modbus(monkeypatch, symo_gen24):
    shared = SharedMockModbus(symo_gen24)
    monkeypatch.setattr(CORE_CONNECTION, shared)
    return shared


@pytest.fixture
def datamanager_modbus(monkeypatch) -> SharedMockModbus:
    """A Symo behind a Datamanager, without a meter (issue 110).

    It answers for a unit it does not serve with exception 11.
    """
    shared = SharedMockModbus(load_fixture("symo_datamanager.json"))
    for unit_id in (METER_UNIT_ID, *DATAMANAGER_METER_UNIT_IDS):
        shared.fail_requests(unit_id, GatewayTargetError())
    monkeypatch.setattr(CORE_CONNECTION, shared)
    return shared


@pytest.fixture
def web_requests(monkeypatch) -> list[str]:
    """Every path asked over HTTP; a Datamanager answers the GEN24 ones with 404."""
    paths: list[str] = []

    def _not_found(method: str, url: str, **options: Any) -> requests.Response:
        del method, options
        paths.append(url.removeprefix("http://192.0.2.10"))
        response = requests.Response()
        response.status_code = 404
        response.url = url
        response._content = b"<html><title>404 Not Found</title></html>"
        return response

    monkeypatch.setattr(froniuswebclient, "_http", _not_found)
    return paths


@pytest.fixture
def reauth_requests(monkeypatch) -> list[str]:
    """The entries that asked Home Assistant for a new login, instead of a real flow.

    A unit test's entry has no loaded integration, so a real reauth flow for
    it would fail in the background after the test.
    """
    requests: list[str] = []
    monkeypatch.setattr(
        ConfigEntry,
        "async_start_reauth",
        lambda entry, hass, **_kwargs: requests.append(entry.entry_id),
    )
    return requests


@pytest.fixture(autouse=True)
def _no_reload_of_an_entry_not_loaded(monkeypatch):
    """Fail a test that schedules the reload of an entry that is not loaded.

    Never set up or already unloaded: Home Assistant calls both not loaded.

    The reload runs the real setup in a task that outlives the test. In CI it
    reached the Modbus guard during teardown and left a storage timer behind,
    and the same test passed in the runs before.
    """
    stray: list[str] = []
    schedule = ConfigEntries.async_schedule_reload

    def _schedule(self, entry_id: str) -> None:
        entry = self.async_get_entry(entry_id)
        if entry is not None and entry.state is ConfigEntryState.NOT_LOADED:
            stray.append(entry_id)
            return
        schedule(self, entry_id)

    monkeypatch.setattr(ConfigEntries, "async_schedule_reload", _schedule)
    yield
    assert not stray, (
        "a reload was scheduled for an entry that is not loaded - request "
        "the reload_requests fixture to record it instead"
    )


@pytest.fixture
def reload_requests(monkeypatch, _no_reload_of_an_entry_not_loaded) -> list[str]:
    """The entries a test asked to reload, instead of a real reload.

    It asks for the guard, so its patch lands after the guard's whatever order
    pytest would pick otherwise.
    """
    requests: list[str] = []
    monkeypatch.setattr(
        ConfigEntries,
        "async_schedule_reload",
        lambda _entries, entry_id: requests.append(entry_id),
    )
    return requests


@pytest.fixture(autouse=True)
def no_deprecation_reported() -> Iterator[None]:
    """Fail a test during which Home Assistant reported the integration.

    What arrived before it fails it too: a deprecated constant reports while
    the tests are collected, and the first test of a run -- or of each xdist
    worker -- is where that can still fail something. Autouse here, above
    the test modules, so pytest sets it up before their fixtures and hass:
    it outlasts Home Assistant and also sees what it reports while stopping.
    The other autouse fixtures in this file start no Home Assistant, so
    their order against this one does not matter.
    """
    REPORTS.check("before this test, outside any test")
    yield
    REPORTS.check("during this test")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call() -> Generator[None, object, object]:
    """Fail a test that stopped the deprecation check hearing reports.

    Checked right after the test body, while its fixtures still hold:
    caplog puts the levels back at its own teardown.
    """
    result = yield
    assert_listening()
    return result
