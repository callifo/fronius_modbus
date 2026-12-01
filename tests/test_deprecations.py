"""Guards: Home Assistant's reports about this integration fail the suite."""

from __future__ import annotations

from contextlib import contextmanager
from functools import partial
import importlib
import logging
import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING
import warnings

import pytest

from homeassistant.helpers import deprecation
from homeassistant.helpers.deprecation import (
    DeprecatedConstant,
    check_if_deprecated_constant,
    deprecated_function,
    deprecated_hass_argument,
    deprecated_substitute,
    get_deprecated,
)
from homeassistant.helpers.frame import ReportBehavior, report_usage

from . import conftest, import_check
from .deprecations import INTEGRATION, REPORTS, assert_listening, import_every_module

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from homeassistant.core import HomeAssistant

# Where Home Assistant looks for the integration behind a call: the frame of
# a file under custom_components/<domain>/. The module's own file name, as
# get_deprecated finds the caller's module by it.
SENSOR_MODULE = f"custom_components.{INTEGRATION}.sensor"
CALLER_FILE = str(importlib.import_module(SENSOR_MODULE).__file__)
# Code outside every integration, as a test helper is: Home Assistant then
# reports without naming anyone.
ELSEWHERE_FILE = str(Path(__file__).parent / "helper.py")
OTHER_INTEGRATION_FILE = "/config/custom_components/other/sensor.py"
CORE_INTEGRATION_FILE = "/usr/lib/homeassistant/components/demo/light.py"

RENAMED_PROPERTY = """
class Entity:
    old_name = 1

    @deprecated_substitute("old_name")
    def new_name(self):
        return 2

Entity().new_name()
"""


@pytest.fixture(autouse=True)
def _no_real_import_from_a_hook_under_test(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[None]:
    """
    Fail a test that lets a hook under test import the integration for real.

    The first import of a module with a deprecated constant reports it, and a
    test that then takes REPORTS throws away the report the run itself
    should fail on: a run of this file alone stayed green over one.
    """
    imported: list[str] = []
    for module in (conftest, import_check):
        monkeypatch.setattr(
            module,
            "import_every_module",
            lambda name=module.__name__: imported.append(name),
        )
    yield
    assert not imported, (
        f"{imported} imported the integration for real; patch import_every_module"
    )


def _call_from(file_name: str, source: str, **names: object) -> None:
    """Run source as if it were a line of that file."""
    code = compile(source, file_name, "exec", dont_inherit=True)
    exec(code, names)  # noqa: S102 -- the frame Home Assistant attributes reports by


def _module_with_a_deprecated_constant() -> ModuleType:
    """A module that deprecates OLD_NAME the way Home Assistant's own do."""
    module = ModuleType("homeassistant.deprecation_test")
    module_globals = vars(module)
    module_globals["_DEPRECATED_OLD_NAME"] = DeprecatedConstant(
        "old", "NEW_NAME", "2099.1"
    )
    module_globals["__getattr__"] = partial(
        check_if_deprecated_constant, module_globals=module_globals
    )
    return module


def _helpers(hass: HomeAssistant) -> dict[str, object]:
    return {
        "old_api": _module_with_a_deprecated_constant(),
        "replaced": deprecated_function("its replacement")(lambda: None),
        "takes_no_hass": deprecated_hass_argument()(lambda: None),
        "report_usage": report_usage,
        "get_deprecated": get_deprecated,
        "deprecated_substitute": deprecated_substitute,
        "LOG": ReportBehavior.LOG,
        "hass": hass,
    }


# Every wording Home Assistant's report helpers use, each from the place
# that makes it ours. Each probe is caught by one rule only: a probe two
# rules catch leaves one of them untested.
REPORT_PROBES = {
    "misuse, from the integration": (
        CALLER_FILE,
        "report_usage('calls something that goes away')",
        "Detected that custom integration",
    ),
    "misuse, from no integration": (
        ELSEWHERE_FILE,
        "report_usage('calls something that goes away', core_behavior=LOG)",
        "Detected code that",
    ),
    "deprecated function, from the integration": (
        CALLER_FILE,
        "replaced()",
        "The deprecated function",
    ),
    "deprecated function, from no integration": (
        ELSEWHERE_FILE,
        "replaced()",
        "The deprecated function",
    ),
    "deprecated constant, from the integration": (
        CALLER_FILE,
        "old_api.OLD_NAME",
        "The deprecated constant OLD_NAME",
    ),
    "hass argument, from no integration": (
        ELSEWHERE_FILE,
        "takes_no_hass(hass)",
        "The deprecated argument hass was passed to",
    ),
    "renamed configuration key, read by the integration": (
        CALLER_FILE,
        "get_deprecated({'old': 1}, 'new', 'old')",
        "'old' is deprecated",
    ),
    "renamed property, on an integration class": (
        CALLER_FILE,
        RENAMED_PROPERTY,
        "'old_name' is deprecated",
    ),
}


@pytest.mark.parametrize("probe", REPORT_PROBES)
async def test_the_deprecation_check_recognises_home_assistants_reports(
    hass: HomeAssistant, probe: str
) -> None:
    """
    Produced by Home Assistant itself: if it rewords one, this fails rather
    than the check going blind.
    """
    file_name, source, opening = REPORT_PROBES[probe]
    names = {"__name__": SENSOR_MODULE} if file_name == CALLER_FILE else {}
    _call_from(file_name, source, **names, **_helpers(hass))

    reported = [record.getMessage() for record in REPORTS.take()]
    assert len(reported) == 1, reported
    assert reported[0].startswith(opening), reported


INHERITS_A_DEPRECATED_MEMBER = """
from typing import Final

class Base:
    old: Final = DeprecatedEntityProperty("native_old", "2099.1")
    native_old = None

    def __init_subclass__(cls):
        migrate_deprecated_entity_members(cls, Base)


class Sensor(Base):
    @property
    def old(self):
        return 1
"""


@pytest.mark.skipif(
    not hasattr(deprecation, "migrate_deprecated_entity_members"),
    reason="Home Assistant reports it from 2026.11 on",
)
@pytest.mark.parametrize(
    ("module", "ours"),
    [
        (SENSOR_MODULE, True),
        (f"custom_components.{INTEGRATION}_dev.sensor", False),
        ("custom_components.other.sensor", False),
    ],
)
def test_the_deprecation_check_recognises_a_deprecated_entity_member(
    caplog: pytest.LogCaptureFixture,
    module: str,
    ours: bool,
) -> None:
    """Home Assistant names the class that provides it, not the integration."""
    names = {**vars(deprecation), "__name__": module}
    _call_from(CALLER_FILE, INHERITS_A_DEPRECATED_MEMBER, **names)
    assert f"{module}::Sensor provides the deprecated old" in caplog.text
    assert len(REPORTS.take()) == ours


def _logs_with_a_traceback() -> None:
    try:
        raise ValueError(f"custom_components/{INTEGRATION}/deprecation-test/module.py")  # noqa: TRY301
    except ValueError:
        logging.getLogger(f"custom_components.{INTEGRATION}.module").warning(
            "Write failed", exc_info=True
        )


NOT_OURS: dict[str, Callable[[HomeAssistant], None]] = {
    "misuse, from another integration": lambda hass: _call_from(
        OTHER_INTEGRATION_FILE, "report_usage('does x')", **_helpers(hass)
    ),
    "deprecated function, from a core integration": lambda hass: _call_from(
        CORE_INTEGRATION_FILE, "replaced()", **_helpers(hass)
    ),
    "renamed configuration key, read elsewhere": lambda hass: _call_from(
        ELSEWHERE_FILE, "get_deprecated({'old': 1}, 'new', 'old')", **_helpers(hass)
    ),
    "own warning quoting the word": lambda _hass: logging.getLogger(
        f"custom_components.{INTEGRATION}.module"
    ).warning("The device calls %s deprecated", "this mode"),
    "own warning with a traceback through a checkout named so": (
        lambda _hass: _logs_with_a_traceback()
    ),
    "renamed configuration key, from a dev copy's logger": lambda _hass: (
        logging.getLogger(f"custom_components.{INTEGRATION}_dev.sensor").warning(
            "'old' is deprecated. Please rename 'old' to 'new' in your "
            "configuration file."
        )
    ),
    "own warning naming the integration on a later line": lambda _hass: (
        logging.getLogger(f"custom_components.{INTEGRATION}").warning(
            "Charger unavailable\nThe deprecated x was used from %s.", INTEGRATION
        )
    ),
}


@pytest.mark.parametrize("case", NOT_OURS)
async def test_the_deprecation_check_lets_other_reports_pass(
    hass: HomeAssistant, case: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Counter-check: each case logs a warning, and none of them is ours."""
    NOT_OURS[case](hass)

    assert any(record.levelno >= logging.WARNING for record in caplog.records)
    assert REPORTS.take() == []


def _a_report(when: str = "does a thing") -> None:
    logging.getLogger("homeassistant.helpers.frame").warning(
        "Detected that custom integration '%s' %s", INTEGRATION, when
    )


def test_a_report_during_a_test_fails_it() -> None:
    _a_report()
    with pytest.raises(AssertionError, match="does a thing"):
        REPORTS.check("during this test")
    REPORTS.check("after the take")


@contextmanager
def _restoring_logging() -> Iterator[None]:
    """Undo what a case does to logging before the test body ends."""
    root = logging.getLogger()
    touched = [
        logging.getLogger(name)
        for name in (f"custom_components.{INTEGRATION}", "homeassistant", UNLISTED)
    ]
    saved = [(logger.level, logger.propagate, logger.disabled) for logger in touched]
    root_level = root.level
    try:
        yield
    finally:
        logging.disable(logging.NOTSET)
        root.setLevel(root_level)
        for logger, (level, propagate, disabled) in zip(touched, saved, strict=True):
            logger.setLevel(level)
            logger.propagate = propagate
            logger.disabled = disabled
        if REPORTS not in root.handlers:
            root.addHandler(REPORTS)


# Deprecation reports arrive on the deprecated object's module: any of
# Home Assistant's loggers, not only the few the helpers name.
UNLISTED = "homeassistant.helpers.device_registry"

SILENCERS: dict[str, Callable[[], None]] = {
    "root level raised": lambda: logging.getLogger().setLevel(logging.ERROR),
    "own logger raised": lambda: logging.getLogger(
        f"custom_components.{INTEGRATION}"
    ).setLevel(logging.ERROR),
    "logging disabled": lambda: logging.disable(logging.WARNING),
    "Home Assistant's loggers cut off": lambda: setattr(
        logging.getLogger("homeassistant"), "propagate", False
    ),
    "check removed": lambda: logging.getLogger().removeHandler(REPORTS),
    "a Home Assistant logger raised": lambda: logging.getLogger(UNLISTED).setLevel(
        logging.ERROR
    ),
    "a Home Assistant logger disabled": lambda: setattr(
        logging.getLogger(UNLISTED), "disabled", True
    ),
}


@pytest.mark.parametrize("silencer", SILENCERS)
def test_the_check_notices_when_it_cannot_hear(silencer: str) -> None:
    """
    What the runtest hook asks after every test body -- which is why this
    one restores logging inside its body.
    """
    assert_listening()
    with _restoring_logging():
        SILENCERS[silencer]()
        with pytest.raises(AssertionError):
            assert_listening()


INNER_TESTS = """
import logging

import pytest


def _report(when):
    logging.getLogger("homeassistant.helpers.frame").warning(
        "Detected that custom integration '{domain}' reports %s", when
    )


_report("at collection")


@pytest.fixture(scope="session")
def reports_on_the_way_out():
    yield
    _report("after the last test")


def test_first():
    pass


def test_reports(reports_on_the_way_out):
    _report("during a test")


def test_hides_the_logs(caplog):
    caplog.set_level(logging.ERROR)
"""


@pytest.mark.e2e
def test_the_suite_fails_on_reports_where_they_happen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The real conftest.py in a pytest run of its own: a report at collection,
    during a test and after the last one, and a test that stops the check
    hearing, each end up as a failure.
    """
    # The outer run's options are not the inner run's: --maxfail=1 would
    # stop it at the first of the failures it has to show.
    monkeypatch.setenv("PYTEST_ADDOPTS", "--maxfail=1")
    (tmp_path / "test_inner.py").write_text(
        INNER_TESTS.format(domain=INTEGRATION), encoding="utf-8"
    )
    repository = Path(__file__).parents[1]
    result = subprocess.run(
        [
            sys.executable,
            # no:respx: this run reads no project ini, and a conftest that does
            # not load Home Assistant first can meet the respx/httpx start trap.
            *("-m", "pytest", "-p", "tests.conftest", "-p", "no:cacheprovider"),
            *("-p", "no:respx"),
            *("-o", "asyncio_mode=auto"),
            *("-o", "asyncio_default_fixture_loop_scope=function"),
            "test_inner.py",
        ],
        cwd=tmp_path,
        env={
            **{
                name: value
                for name, value in os.environ.items()
                if not name.startswith("PYTEST_")
            },
            "PYTHONPATH": str(repository),
        },
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    output = result.stdout + result.stderr

    assert result.returncode == pytest.ExitCode.TESTS_FAILED, output
    for expected in (
        "reported before this test, outside any test",
        "reports at collection",
        "reported during this test",
        "reports during a test",
        "no longer reach the deprecation check",
        "reported after the last test",
        "reports after the last test",
    ):
        assert expected in output, output


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED),
        (pytest.ExitCode.NO_TESTS_COLLECTED, pytest.ExitCode.TESTS_FAILED),
        (pytest.ExitCode.INTERRUPTED, pytest.ExitCode.INTERRUPTED),
        (pytest.ExitCode.USAGE_ERROR, pytest.ExitCode.USAGE_ERROR),
    ],
)
def test_a_report_after_the_last_test_keeps_a_more_telling_exit_status(
    before: pytest.ExitCode,
    after: pytest.ExitCode,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An interrupted or misused run keeps the exit status that says why."""
    monkeypatch.setattr(conftest, "import_every_module", lambda: None)
    _a_report()
    session = SimpleNamespace(exitstatus=before)
    conftest.pytest_sessionfinish(session)  # type: ignore[arg-type]
    REPORTS.take()
    assert session.exitstatus == after


def _breaks_on_import() -> None:
    raise SyntaxError("invalid syntax (diagnostics.py, line 1)")


def test_a_module_that_does_not_import_fails_a_passing_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(conftest, "import_every_module", _breaks_on_import)
    session = SimpleNamespace(exitstatus=pytest.ExitCode.OK)
    conftest.pytest_sessionfinish(session)  # type: ignore[arg-type]
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED
    assert "diagnostics.py" in capsys.readouterr().err


def test_a_failed_run_is_left_as_it_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A collection error stays exit 2: nothing is imported over it."""
    imported: list[bool] = []
    monkeypatch.setattr(conftest, "import_every_module", lambda: imported.append(True))
    session = SimpleNamespace(exitstatus=pytest.ExitCode.INTERRUPTED)
    conftest.pytest_sessionfinish(session)  # type: ignore[arg-type]
    assert session.exitstatus == pytest.ExitCode.INTERRUPTED
    assert imported == []


def test_the_end_of_a_run_imports_what_no_selected_test_did(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A partial run still sees a deprecated constant in any module."""
    monkeypatch.setattr(conftest, "import_every_module", _a_report)
    session = SimpleNamespace(exitstatus=pytest.ExitCode.OK)
    conftest.pytest_sessionfinish(session)  # type: ignore[arg-type]
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


def test_the_import_check_fails_on_a_report(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(import_check, "import_every_module", _a_report)
    assert import_check.main() == 1
    monkeypatch.setattr(import_check, "import_every_module", lambda: None)
    assert import_check.main() == 0


def test_importing_the_integration_reports_no_deprecation() -> None:
    """
    A deprecated constant reports when a module imports it. The modules no
    selected test imports are imported here, and at the end of every run.
    """
    import_every_module()
    REPORTS.check("while importing the integration")


@pytest.mark.parametrize("category", [DeprecationWarning, PendingDeprecationWarning])
def test_a_deprecation_warning_in_the_integration_fails(
    category: type[Warning],
) -> None:
    """pyproject.toml turns them into errors, for this package only."""
    with pytest.raises(category):
        warnings.warn_explicit(
            "old", category, CALLER_FILE, 1, module=f"custom_components.{INTEGRATION}.x"
        )
    with warnings.catch_warnings(record=True) as elsewhere:
        warnings.warn_explicit("old", category, "other.py", 1, module="other")
    assert len(elsewhere) == 1
