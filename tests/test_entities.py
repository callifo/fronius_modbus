"""Entity descriptions read against a real runtime, and the total-sensor behaviour."""

import asyncio
from dataclasses import replace
from datetime import timedelta
import logging
import time
from types import SimpleNamespace

from modbus_connection import (
    ModbusConnectionError,
    ModbusTimeoutError,
    ServerDeviceFailureError,
)
import pytest

from custom_components.fronius_modbus import entities, entity as entity_module
from custom_components.fronius_modbus.const import (
    DOMAIN,
    INVERTER_CONTROL_STATE_VALUES,
    INVERTER_CONTROLS,
    UNKNOWN_STATE,
    bitmask_to_string,
)
from custom_components.fronius_modbus.coordinator import (
    FroniusModbusCoordinator,
    FroniusRuntimeData,
    FroniusWebCoordinator,
)
from custom_components.fronius_modbus.fronius_modbus_api.device import FroniusInverter
from custom_components.fronius_modbus.fronius_modbus_api.exceptions import (
    ControlUnavailable,
)
from custom_components.fronius_modbus.fronius_modbus_api.storage import (
    ExtendedMode,
    StorageControl,
)
from custom_components.fronius_modbus.froniuswebclient import (
    FroniusWebAuthError,
    FroniusWebResponseError,
    FroniusWebUnreachable,
)
from custom_components.fronius_modbus.inverter_events import InverterEvent
from custom_components.fronius_modbus.sensor import FroniusSensor
from custom_components.fronius_modbus.web_control import WebData
from homeassistant.exceptions import HomeAssistantError

from .conftest import INVERTER_UNIT_ID, METER_UNIT_ID, NO_INVERTER_CAP_W
from .device_infos import device_info_field
from .ha_test_plugin import MockConfigEntry
from .test_web_control import make_control

# MinRsvPct in the captured fixture; the model-124 scale factor is -2.
SOC_MINIMUM_ADDRESS = 40350

# A rejected login asks Home Assistant for a new one; here it is only recorded.
pytestmark = pytest.mark.usefixtures("reauth_requests")


@pytest.fixture
def entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"host": "192.0.2.1"})
    entry.add_to_hass(hass)
    return entry


async def make_runtime(
    hass, entry, connection, meter_unit_ids=(METER_UNIT_ID,)
) -> FroniusRuntimeData:
    """A FroniusRuntimeData built on a fully-refreshed Modbus coordinator."""
    device = FroniusInverter(
        connection.for_unit(INVERTER_UNIT_ID),
        INVERTER_UNIT_ID,
        {unit_id: connection.for_unit(unit_id) for unit_id in meter_unit_ids},
    )
    coordinator = FroniusModbusCoordinator(
        hass,
        entry,
        device,
        interval=timedelta(seconds=10),
        primary_meter_unit_id=METER_UNIT_ID,
        meter_locations={METER_UNIT_ID: 0},
    )
    await coordinator.async_refresh()
    return FroniusRuntimeData(
        device=device,
        modbus=coordinator,
        web=None,
        web_control=None,
        meter_locations={METER_UNIT_ID: 0},
        primary_meter_unit_id=METER_UNIT_ID,
    )


@pytest.fixture
async def runtime(hass, entry, connection):
    return await make_runtime(hass, entry, connection)


def _description(descriptions, key):
    return next(d for d in descriptions if d.key == key)


def _report(sensor, value) -> None:
    """Deliver one poll reporting `value`, leaving the shared table alone.

    The description is swapped on the sensor rather than mutated: the table's
    instances are shared across every test in the session. The poll is what
    the coordinator would deliver; reading the property alone judges nothing.
    """
    sensor.entity_description = replace(
        sensor.entity_description, value_fn=lambda r: value
    )
    sensor._observe_poll()


def _total_sensor(runtime, entry, hass):
    description = _description(entities.sensor_descriptions(runtime), "acenergy")
    sensor = entity_module.FroniusTotalSensor(runtime, entry, description)
    sensor.hass = hass
    sensor._observe_poll()
    return sensor


async def test_sensor_descriptions_carry_the_polled_values(runtime):
    descriptions = entities.sensor_descriptions(runtime)
    assert _description(descriptions, "acpower").value_fn(runtime) == 3075.1
    assert _description(descriptions, "meter_200_power").value_fn(runtime) == 30.0
    assert (
        _description(descriptions, "mppt_module_0_dc_power").value_fn(runtime) == 2908.2
    )
    assert not any(d.key.startswith("mppt_module_2_") for d in descriptions)


async def test_a_meter_entity_is_unavailable_after_its_meter_fails(
    hass, entry, runtime, connection
):
    description = _description(entities.sensor_descriptions(runtime), "meter_200_power")
    entity = entity_module.FroniusEntity(runtime, entry, description)
    entity.hass = hass
    assert entity.available is True

    meter_unit = connection.for_unit(METER_UNIT_ID)
    meter_unit.fail_requests(ModbusTimeoutError())
    await runtime.modbus.async_refresh()

    assert entity.available is False


async def test_a_total_sensor_keeps_its_value_when_a_poll_reports_none(
    hass, entry, runtime
):
    sensor = _total_sensor(runtime, entry, hass)

    assert sensor.native_value == 33187794.59

    # A poll that reports no value, the same way a real Modbus timeout on "wh"
    # alone would. The description is swapped on the sensor rather than mutated:
    # the table's instances are shared across every test in the session.
    _report(sensor, None)
    assert sensor.native_value == 33187794.59


async def test_a_total_sensor_ignores_a_lower_value(hass, entry, runtime):
    sensor = _total_sensor(runtime, entry, hass)

    assert sensor.native_value == 33187794.59

    _report(sensor, 33187794.58)
    assert sensor.native_value == 33187794.59


async def test_a_total_sensor_ignores_an_implausible_jump(hass, entry, runtime):
    sensor = _total_sensor(runtime, entry, hass)

    assert sensor.native_value == 33187794.59

    # A literal jump, not the module's own limit: reading the constant back
    # would make the test agree with whatever the module says.
    too_high = 33187794.59 + 200_000
    _report(sensor, too_high)
    assert sensor.native_value == 33187794.59


async def test_a_total_sensor_accepts_a_plausible_higher_value(hass, entry, runtime):
    sensor = _total_sensor(runtime, entry, hass)

    assert sensor.native_value == 33187794.59

    higher = 33187794.59 + entity_module.TOTAL_INCREASING_MAX_STEP_WH - 1
    _report(sensor, higher)
    assert sensor.native_value == higher


async def test_an_entity_without_placeholders_does_not_crash_on_its_name(
    hass, entry, runtime
):
    """A description with no translation_placeholders must not touch the attribute HA owns."""
    description = _description(entities.sensor_descriptions(runtime), "acpower")
    assert description.translation_placeholders is None

    entity = FroniusSensor.create(runtime, entry, description)
    entity.hass = hass

    assert isinstance(entity.translation_placeholders, dict)
    assert entity.has_entity_name is True


@pytest.mark.parametrize("known_before", [False, True])
def test_the_storage_mode_select_is_unavailable_while_its_registers_are_unread(
    known_before,
):
    """It showed Auto, or the last mode, as if the inverter had reported it."""
    storage = SimpleNamespace(
        stor_ctl_mod=None,
        in_w_rte=None,
        out_w_rte=None,
        cha_gri_set=None,
        min_rsv_pct=None,
    )
    control = StorageControl(
        storage, max_charge_rate_w=10000, max_discharge_rate_w=10000
    )
    if known_before:
        storage.stor_ctl_mod, storage.in_w_rte, storage.out_w_rte = 2, 100.0, 0.0
        control.sync_from_device()
        storage.stor_ctl_mod = None
    control.sync_from_device()
    select = next(
        d for d in entities._SELECT_DESCRIPTIONS if d.key == "ext_control_mode"
    )

    assert select.available_fn(SimpleNamespace(storage_control=control)) is False


async def test_an_invalid_soc_minimum_writes_nothing(hass, entry, connection):
    """Modbus and the web API must not end up disagreeing about the reserve."""
    runtime = await make_runtime(hass, entry, connection)
    web_control = make_control(hass)
    web_control._client.battery.update(
        HYB_EM_MODE=1, BAT_M0_SOC_MODE="manual", BAT_M0_SOC_MAX=20
    )
    await web_control.async_refresh()
    runtime = replace(runtime, web_control=web_control)

    writes = []
    connection.for_unit(INVERTER_UNIT_ID).on_write(writes.append)
    try:
        with pytest.raises(ValueError):
            await runtime.async_set_soc_minimum(50)
    finally:
        web_control.shutdown()

    assert writes == []


@pytest.mark.parametrize("web_control_kept", [True, False])
async def test_a_soc_minimum_without_the_web_login_writes_nothing(
    hass, entry, connection, web_control_kept
):
    """With the login lost, or never there, the reserve went to Modbus alone
    and the inverter's own minimum stayed behind without a word.
    """
    runtime = await make_runtime(hass, entry, connection)
    web_control = make_control(hass)
    web_control._client = None
    runtime = replace(runtime, web_control=web_control if web_control_kept else None)

    writes = []
    connection.for_unit(INVERTER_UNIT_ID).on_write(writes.append)
    try:
        with pytest.raises(ControlUnavailable) as raised:
            await runtime.async_set_soc_minimum(30)
    finally:
        web_control.shutdown()

    assert raised.value.key == "soc_minimum_login_lost"
    assert writes == []


async def test_a_soc_minimum_without_the_web_api_goes_to_modbus(hass, connection):
    """An entry set up without the web API has only the Modbus reserve."""
    entry = MockConfigEntry(
        domain=DOMAIN, data={"host": "192.0.2.1", "api_username": "none"}
    )
    entry.add_to_hass(hass)
    runtime = await make_runtime(hass, entry, connection)

    writes = []
    connection.for_unit(INVERTER_UNIT_ID).on_write(writes.append)
    await runtime.async_set_soc_minimum(30)

    assert writes


async def test_a_concurrent_maximum_cannot_slip_between_check_and_write(
    hass, entry, connection
):
    """The check ran outside the web lock, so Modbus took a refused minimum."""
    runtime = await make_runtime(hass, entry, connection)
    web_control = make_control(hass)
    web_control._client.battery.update(HYB_EM_MODE=1, BAT_M0_SOC_MODE="manual")
    await web_control.async_refresh()
    runtime = replace(runtime, web_control=web_control)
    storage = runtime.storage_control
    entered = asyncio.Event()
    resume = asyncio.Event()
    write_minimum = storage.set_minimum_reserve

    async def paused_write(percent):
        entered.set()
        await resume.wait()
        await write_minimum(percent)

    storage.set_minimum_reserve = paused_write
    try:
        minimum = asyncio.create_task(runtime.async_set_soc_minimum(50))
        await entered.wait()
        maximum = asyncio.create_task(web_control.set_soc_maximum(20))
        await asyncio.sleep(0)
        resume.set()
        await minimum
        with pytest.raises(ValueError):
            await maximum
    finally:
        web_control.shutdown()

    # Read the register itself, not the cached decode: the point is what the
    # device ended up with.
    assert connection.for_unit(INVERTER_UNIT_ID).holding[SOC_MINIMUM_ADDRESS] == 5000
    assert web_control.data.soc_min == 50


async def test_a_total_sensor_follows_a_genuine_counter_reset(hass, entry, runtime):
    """A replaced meter really does restart at zero; refusing that forever freezes the sensor."""
    sensor = _total_sensor(runtime, entry, hass)
    assert sensor.native_value == 33187794.59

    for _ in range(entity_module.TOTAL_INCREASING_RESET_POLLS - 1):
        _report(sensor, 120.0)
        assert sensor.native_value == 33187794.59
    _report(sensor, 120.0)
    assert sensor.native_value == 120.0


async def test_an_ignored_counter_glitch_is_no_warning(hass, entry, runtime, caplog):
    """A meter briefly reporting less is handled; only an adopted jump is worth a warning."""
    sensor = _total_sensor(runtime, entry, hass)

    with caplog.at_level(logging.DEBUG, logger=entity_module.__name__):
        for _ in range(entity_module.TOTAL_INCREASING_RESET_POLLS - 1):
            _report(sensor, 120.0)
        ignored = [
            r.levelno for r in caplog.records if r.name == entity_module.__name__
        ]
        caplog.clear()
        _report(sensor, 120.0)
        adopted = [
            r.levelno for r in caplog.records if r.name == entity_module.__name__
        ]

    assert ignored == [logging.DEBUG] * (entity_module.TOTAL_INCREASING_RESET_POLLS - 1)
    assert adopted == [logging.WARNING]


async def test_a_total_sensor_reset_needs_consecutive_lower_polls(hass, entry, runtime):
    """A missing poll between lower readings must not count toward a counter reset."""
    sensor = _total_sensor(runtime, entry, hass)
    assert sensor.native_value == 33187794.59

    _report(sensor, 120.0)
    assert sensor.native_value == 33187794.59
    _report(sensor, None)
    assert sensor.native_value == 33187794.59
    _report(sensor, 120.0)
    assert sensor.native_value == 33187794.59
    _report(sensor, 120.0)
    assert sensor.native_value == 33187794.59

    # Three CONSECUTIVE lower polls, with no gap, still adopt the reset.
    other_sensor = _total_sensor(runtime, entry, hass)
    assert other_sensor.native_value == 33187794.59
    for _ in range(entity_module.TOTAL_INCREASING_RESET_POLLS - 1):
        _report(other_sensor, 120.0)
        assert other_sensor.native_value == 33187794.59
    _report(other_sensor, 120.0)
    assert other_sensor.native_value == 120.0


async def test_an_absent_first_meter_does_not_renumber_the_second(
    hass, entry, connection
):
    """A meter that is unplugged must not move the next one's display position.

    The position is a label the user sees on the device; deriving it from the
    meters that answered would rename "Meter 2" to "Meter 1" the moment the
    first one stops responding.
    """
    absent_unit_id = METER_UNIT_ID - 1
    runtime = await make_runtime(
        hass, entry, connection, meter_unit_ids=(absent_unit_id, METER_UNIT_ID)
    )
    assert list(runtime.device.meters) == [METER_UNIT_ID]

    info = entity_module.device_info(runtime, entry, "meter", METER_UNIT_ID)

    assert str(device_info_field(info, "name")).endswith("Meter 2")


async def test_an_enum_value_outside_its_options_reads_unknown(runtime, entry):
    """StActCtl bit 3 read "bit 3 undefined", and every state write failed."""
    description = replace(
        _description(entities.sensor_descriptions(runtime), "inverter_controls"),
        value_fn=lambda r: bitmask_to_string(1 << 3, INVERTER_CONTROLS, "normal"),
    )

    sensor = FroniusSensor.create(runtime, entry, description)

    assert sensor.native_value == UNKNOWN_STATE


async def test_the_inverter_controls_are_no_storage_mode(runtime):
    """The inverter's StActCtl showed as "Core storage control mode"."""
    descriptions = entities.sensor_descriptions(runtime)
    inverter = _description(descriptions, "inverter_controls")
    storage = _description(descriptions, "control_mode")

    assert inverter.translation_key == "inverter_controls"
    assert inverter.options == [*INVERTER_CONTROL_STATE_VALUES, UNKNOWN_STATE]
    assert not set(INVERTER_CONTROL_STATE_VALUES) & set(storage.options)


async def test_every_enum_sensor_value_is_one_of_its_options(runtime):
    """The zero-flag control state read "Normal" while the options said "normal"."""
    offenders = [
        (description.key, description.value_fn(runtime))
        for description in entities.sensor_descriptions(runtime)
        if description.options is not None
        and description.value_fn(runtime) is not None
        and description.value_fn(runtime) not in description.options
    ]
    assert offenders == []


async def test_storage_rate_numbers_follow_the_storage_report(
    runtime, entry, inverter_unit
):
    """The rate numbers stayed available while every storage register read failed."""
    address = runtime.device.storage.resolved_fields["model_id"].address
    inverter_unit.fail_read(address, ModbusTimeoutError())
    await runtime.modbus.async_refresh()
    description = next(
        d for d in entities.number_descriptions(runtime) if d.key == "charge_limit"
    )
    entity = entity_module.FroniusEntity(runtime, entry, description)
    assert "storage" in runtime.modbus.data.report.failed
    assert entity.available is False


async def test_a_total_sensor_follows_a_large_but_sustained_gap(hass, entry, runtime):
    """After a gap above the step limit every later reading was rejected forever."""
    sensor = _total_sensor(runtime, entry, hass)
    original = sensor.native_value
    for increment in range(1, entity_module.TOTAL_INCREASING_RESET_POLLS + 1):
        _report(
            sensor, original + entity_module.TOTAL_INCREASING_MAX_STEP_WH + increment
        )
    assert sensor.native_value > original


async def test_reading_a_total_sensor_does_not_count_as_a_poll(hass, entry, runtime):
    """Three property reads of one bad sample were taken for three polls."""
    sensor = _total_sensor(runtime, entry, hass)
    original = sensor.native_value
    _report(sensor, 120.0)
    reads = [
        sensor.native_value for _ in range(entity_module.TOTAL_INCREASING_RESET_POLLS)
    ]
    assert reads == [original] * entity_module.TOTAL_INCREASING_RESET_POLLS


async def test_web_controls_go_unavailable_when_the_customer_login_is_rejected(
    hass, entry, runtime
):
    """After a rejected login the switches stayed available and did nothing."""
    control = make_control(hass)
    runtime.web_control = control
    runtime.web = FroniusWebCoordinator(
        hass, entry, control, interval=timedelta(seconds=60)
    )
    try:
        await runtime.web.async_refresh()
        description = next(
            d
            for d in entities.switch_descriptions(runtime)
            if d.key == "api_solar_api_enabled"
        )
        entity = entity_module.FroniusEntity(runtime, entry, description)
        assert entity.available
        control._client.get_inverter_info = lambda: (_ for _ in ()).throw(
            FroniusWebAuthError("rejected")
        )
        await runtime.web.async_refresh()
        assert not control.configured
        assert not entity.available
    finally:
        control.shutdown()


# The model-103 header in the captured fixture: failing it fails the inverter report.
INVERTER_HEADER_ADDRESS = 40069


async def test_failed_polls_do_not_confirm_a_bad_energy_sample(
    hass, entry, runtime, inverter_unit
):
    """A failed read keeps the last decoded value, which confirmed itself."""
    sensor = _total_sensor(runtime, entry, hass)
    original = sensor.native_value

    _report(sensor, 120.0)
    inverter_unit.fail_read(INVERTER_HEADER_ADDRESS, ServerDeviceFailureError())
    for _ in range(entity_module.TOTAL_INCREASING_RESET_POLLS):
        await runtime.modbus.async_refresh()
        assert "inverter" in runtime.modbus.data.report.failed
        _report(sensor, 120.0)

    assert sensor.native_value == original


# The window the integration opens around a web battery write.
TOLERATED_OUTAGE_SECONDS = 30


async def test_a_retained_poll_does_not_confirm_a_bad_energy_sample(
    hass, entry, runtime, inverter_unit
):
    """Inside the tolerance window the old poll was served again as a fresh one."""
    sensor = _total_sensor(runtime, entry, hass)
    original = sensor.native_value

    _report(sensor, 120.0)
    runtime.modbus.tolerate_failures_until(time.monotonic() + TOLERATED_OUTAGE_SECONDS)
    inverter_unit.fail_requests(ModbusConnectionError())
    for _ in range(entity_module.TOTAL_INCREASING_RESET_POLLS):
        await runtime.modbus.async_refresh()
        assert runtime.modbus.last_update_success
        _report(sensor, 120.0)

    assert sensor.native_value == original


# The model-103 header; failing it fails the inverter report.
INVERTER_HEADER_ADDRESS = 40069
# Model-122 StActCtl (low word) and model-123 WMaxLim_Ena in the captured fixture.
STATUS_ACTIVE_CONTROLS_ADDRESS = 40216
LIMIT_ENABLE_ADDRESS = 40236
ABSOLUTE_LIMIT_REACHED = "ACBRIDGE_VALUE_POWERACTIVE_PRODUCTION_LIMIT_REACHED_U8"
RELATIVE_LIMIT_REACHED = (
    "ACBRIDGE_VALUE_POWERACTIVE_RELATIVE_PRODUCTION_LIMIT_REACHED_U8"
)


def with_limit_flags(
    runtime, absolute: float, relative: float, *, fresh: bool = True
) -> None:
    """The component answer as the inverter sends it, 0.0 or 1.0."""
    runtime.web = SimpleNamespace(
        data=WebData(
            inverter_readings={
                ABSOLUTE_LIMIT_REACHED: absolute,
                RELATIVE_LIMIT_REACHED: relative,
            }
        ),
        last_update_success=fresh,
    )


async def test_an_export_limit_holding_the_inverter_is_a_throttle_reason(
    hass, entry, connection
):
    """Held at a 400 W export limit, the sensor said "not throttled" all day."""
    runtime = await make_runtime(hass, entry, connection)
    with_limit_flags(runtime, absolute=1.0, relative=0.0)
    description = _description(entities.sensor_descriptions(runtime), "throttle_reason")

    assert description.value_fn(runtime) == "feed_in_limit"


async def test_an_ac_limit_that_is_set_but_not_reached_is_no_throttling(
    hass, entry, connection, inverter_unit
):
    """Measured: an AC limit at 100 % (or above the output) sets StActCtl bit 0
    and read as "active power control" or "several" while nothing throttled."""
    inverter_unit.holding[STATUS_ACTIVE_CONTROLS_ADDRESS + 1] = 1
    inverter_unit.holding[LIMIT_ENABLE_ADDRESS] = 1
    runtime = await make_runtime(hass, entry, connection)
    assert runtime.device.status.st_act_ctl == 1
    assert runtime.device.controls.w_max_lim_ena == 1
    with_limit_flags(runtime, absolute=0.0, relative=0.0)
    description = _description(entities.sensor_descriptions(runtime), "throttle_reason")

    assert description.value_fn(runtime) == "none"


async def test_limit_flags_from_a_failed_web_poll_are_no_answer(
    hass, entry, connection
):
    """The web coordinator keeps its last data after a failure; a limit may have
    lifted or set since."""
    runtime = await make_runtime(hass, entry, connection)
    with_limit_flags(runtime, absolute=1.0, relative=0.0, fresh=False)
    description = _description(entities.sensor_descriptions(runtime), "throttle_reason")

    assert description.value_fn(runtime) is None


async def test_a_stale_inverter_report_leaves_the_throttle_reason_unknown(
    hass, entry, connection, inverter_unit
):
    """The operating state of a poll that did not read model 103 is no answer."""
    runtime = await make_runtime(hass, entry, connection)
    with_limit_flags(runtime, absolute=0.0, relative=0.0)
    description = _description(entities.sensor_descriptions(runtime), "throttle_reason")
    assert description.value_fn(runtime) == "none"

    inverter_unit.fail_read(INVERTER_HEADER_ADDRESS, ServerDeviceFailureError())
    await runtime.modbus.async_refresh()

    assert description.value_fn(runtime) is None


async def test_without_the_component_flags_the_throttle_reason_is_unknown(
    hass, entry, connection
):
    """The Modbus signals only say a limit is set, not that it holds."""
    runtime = await make_runtime(hass, entry, connection)
    description = _description(entities.sensor_descriptions(runtime), "throttle_reason")

    assert description.value_fn(runtime) is None


async def test_the_battery_web_fields_show_once_storage_and_web_are_there(
    hass, entry, connection
):
    """The backup reserve and the SoC mode come from the web API's battery config."""
    runtime = await make_runtime(hass, entry, connection)
    assert not any(
        d.key == "backup_reserve" for d in entities.number_descriptions(runtime)
    )

    web_control = make_control(hass)
    web_control._client.battery.update(HYB_BACKUP_RESERVED=35)
    await web_control.async_refresh()
    runtime = replace(
        runtime, web_control=web_control, web=SimpleNamespace(data=web_control.data)
    )
    try:
        reserve = _description(entities.number_descriptions(runtime), "backup_reserve")
        soc_mode = _description(entities.select_descriptions(runtime), "api_soc_mode")
        assert reserve.value_fn(runtime) == 35
        assert soc_mode.value_fn(runtime) == "automatic"
        assert soc_mode.options == ["automatic", "manual"]
        await soc_mode.set_fn(runtime, 1)
        assert web_control._client.calls[-1] == ("soc_mode", "manual")
        assert not any(
            d.key == "api_soc_mode" for d in entities.sensor_descriptions(runtime)
        )
    finally:
        web_control.shutdown()


async def test_the_web_soc_limits_are_writable_in_manual_soc_mode_alone(
    hass, entry, connection
):
    """SoC Maximum used to hang on the energy-management mode, the wrong switch."""
    runtime = await make_runtime(hass, entry, connection)
    web_control = make_control(hass)
    web_control._client.battery.update(
        HYB_EM_MODE=0, BAT_M0_SOC_MODE="manual", BAT_M0_SOC_MIN=15
    )
    await web_control.async_refresh()
    runtime = replace(
        runtime, web_control=web_control, web=SimpleNamespace(data=web_control.data)
    )
    try:
        numbers = entities.number_descriptions(runtime)
        maximum = _description(numbers, "soc_maximum")
        minimum = _description(numbers, "api_soc_minimum")
        assert maximum.available_fn(runtime)
        assert minimum.available_fn(runtime)
        assert minimum.value_fn(runtime) == 15
        await minimum.set_fn(runtime, 25)
    finally:
        web_control.shutdown()
    assert web_control._client.calls[-1] == ("soc", 25, None)


def power_limits(**active_power) -> dict:
    return {
        "exportLimits": {
            "activePower": {
                "softLimit": {"enabled": True, "powerLimit": 7000},
                **active_power,
            }
        }
    }


@pytest.mark.parametrize(
    ("config", "available"),
    [
        (power_limits(activated=False), False),
        (power_limits(activated=True), True),
        # Firmware without the switch: as before, the number stays usable.
        (power_limits(), True),
    ],
)
async def test_the_export_soft_limit_is_greyed_out_while_power_control_is_off(
    hass, entry, connection, config, available
):
    """Issue 154: with Power Control off, firmware 1.41 refused every soft limit."""
    runtime = await make_runtime(hass, entry, connection)
    web_control = make_control(hass, api_username="technician")
    web_control._client.get_export_limit_config = lambda: config
    await web_control.async_refresh()
    runtime = replace(
        runtime, web_control=web_control, web=SimpleNamespace(data=web_control.data)
    )
    try:
        soft_limit = _description(
            entities.number_descriptions(runtime), "export_soft_limit"
        )
        assert soft_limit.available_fn(runtime) is available
    finally:
        web_control.shutdown()


@pytest.mark.parametrize(
    ("active_power", "highest"),
    [
        ({"hardLimit": {"enabled": False, "powerLimit": 0}}, NO_INVERTER_CAP_W),
        # Above the inverter's own rated power: other generation adds up at the meter.
        ({"hardLimit": {"enabled": True, "powerLimit": 30000}}, 30000),
        ({"hardLimit": {"enabled": True, "powerLimit": 9000}}, 9000),
        # Firmware 1.42: the protection limit may not be below the soft limit either.
        (
            {
                "hardLimit": {"enabled": True, "powerLimit": 9000},
                "protectionLimit": {"enabled": True, "acPowerInstalled": 8000},
            },
            8000,
        ),
        (
            {"protectionLimit": {"enabled": False, "acPowerInstalled": 8000}},
            NO_INVERTER_CAP_W,
        ),
    ],
)
async def test_the_export_soft_limit_is_bounded_by_the_inverters_limits_not_its_power(
    hass, entry, connection, active_power, highest
):
    """Issue 154: the export limit acts at the grid meter, not at one inverter.

    The inverter refuses a soft limit above an enabled hard or protection limit
    and sets no other bound; capping it at the rated power blocked an 8 kW limit
    for a 6 kW inverter beside other generation.
    """
    runtime = await make_runtime(hass, entry, connection)
    web_control = make_control(hass, api_username="technician")
    web_control._client.get_export_limit_config = lambda: power_limits(
        activated=True, **active_power
    )
    await web_control.async_refresh()
    runtime = replace(
        runtime, web_control=web_control, web=SimpleNamespace(data=web_control.data)
    )
    try:
        soft_limit = _description(
            entities.number_descriptions(runtime), "export_soft_limit"
        )
        dynamic = soft_limit.max_fn(runtime)
        assert (soft_limit.native_max_value if dynamic is None else dynamic) == highest
    finally:
        web_control.shutdown()


# Model-203 TotWhExp of the captured meter: two registers, 0 is SunSpec's "not accumulated".
METER_EXPORTED_ADDRESS = 40107


async def test_a_zero_accumulator_is_no_reading_not_a_reset(
    hass, entry, connection, caplog
):
    """Issue 125: after a firmware update the meter served 0 Wh for a while.

    Upstream's guard refused it on every poll and logged each time; a guard that
    adopted it after three polls would hand the energy dashboard a false reset.
    The library decodes an accumulator of 0 as None, and None is no observation.
    """
    runtime = await make_runtime(hass, entry, connection)
    description = _description(
        entities.sensor_descriptions(runtime), "meter_200_exported"
    )
    sensor = entity_module.FroniusTotalSensor(runtime, entry, description)
    sensor.hass = hass
    before = sensor.native_value
    assert before

    meter = connection.for_unit(METER_UNIT_ID)
    meter.holding[METER_EXPORTED_ADDRESS] = 0
    meter.holding[METER_EXPORTED_ADDRESS + 1] = 0
    with caplog.at_level(logging.WARNING):
        for _ in range(entity_module.TOTAL_INCREASING_RESET_POLLS + 1):
            await runtime.modbus.async_refresh()
            sensor._observe_poll()

    assert description.value_fn(runtime) is None
    assert sensor.native_value == before
    assert not [r for r in caplog.records if r.name == entity_module.__name__]


async def test_an_unreachable_web_interface_is_a_translated_error():
    """FroniusWebUnreachable is an OSError, which no write mapped.

    A web control used while the inverter's web server was down ended in an
    untranslated error with a traceback.
    """

    async def unreachable():
        raise FroniusWebUnreachable("ConnectionError")

    with pytest.raises(HomeAssistantError) as raised:
        await entity_module.FroniusEntity.async_run_write(None, unreachable)

    assert raised.value.translation_key == "web_api_unreachable"


async def test_grid_charging_that_the_web_api_refuses_is_an_error(
    hass, entry, connection
):
    """The web failure was only a warning; the user saw success.

    The Modbus mode is already switched when the web charge flags fail, so the
    error says that the mode is set and grid charging is not.
    """
    runtime = await make_runtime(hass, entry, connection)
    web_control = make_control(hass)

    def refuse(charge_from_grid=None, charge_from_ac=None):
        raise FroniusWebResponseError("HTTP 500 on /api/config/batteries", 500)

    web_control._client.set_battery_charge_sources = refuse
    await web_control.async_refresh()
    runtime = replace(
        runtime, web_control=web_control, web=SimpleNamespace(data=web_control.data)
    )
    try:
        with pytest.raises(ControlUnavailable) as raised:
            await runtime.async_set_extended_mode(ExtendedMode.CHARGE_FROM_GRID)
    finally:
        web_control.shutdown()

    assert raised.value.key == "grid_charge_sources_failed"
    assert runtime.storage_control.extended_mode is ExtendedMode.CHARGE_FROM_GRID


@pytest.mark.parametrize("web_control_kept", [True, False])
async def test_grid_charging_without_the_web_login_is_an_error(
    hass, entry, connection, web_control_kept
):
    """With the login lost, or never there, the charge sources
    were skipped without a word, and grid charging could stay at about 500 W.
    """
    runtime = await make_runtime(hass, entry, connection)
    web_control = make_control(hass)
    web_control._client = None
    runtime = replace(runtime, web_control=web_control if web_control_kept else None)
    try:
        with pytest.raises(ControlUnavailable) as raised:
            await runtime.async_set_extended_mode(ExtendedMode.CHARGE_FROM_GRID)
    finally:
        web_control.shutdown()

    assert raised.value.key == "grid_charge_sources_login_lost"
    assert runtime.storage_control.extended_mode is ExtendedMode.CHARGE_FROM_GRID


async def test_grid_charging_without_the_web_api_is_no_error(hass, connection):
    """An entry set up without the web API leaves the toggles to the owner."""
    entry = MockConfigEntry(
        domain=DOMAIN, data={"host": "192.0.2.1", "api_username": "none"}
    )
    entry.add_to_hass(hass)
    runtime = await make_runtime(hass, entry, connection)

    await runtime.async_set_extended_mode(ExtendedMode.CHARGE_FROM_GRID)

    assert runtime.storage_control.extended_mode is ExtendedMode.CHARGE_FROM_GRID


# The meter's per-phase energy counters: model 203 starts at 40069 on this
# capture, TotWhExpPhA-C at offsets 40/42/44 and TotWhImpPhA-C at 48/50/52.
_METER_MODEL_ADDRESS = 40069
_PHASE_ENERGY_OFFSETS = {
    "TotWhExpPhA": 40,
    "TotWhExpPhB": 42,
    "TotWhExpPhC": 44,
    "TotWhImpPhA": 48,
    "TotWhImpPhB": 50,
    "TotWhImpPhC": 52,
}


def counting_per_phase(connection) -> None:
    """Give the captured meter per-phase counters; the capture's meter reports 0."""
    holding = connection.for_unit(METER_UNIT_ID)
    for index, offset in enumerate(_PHASE_ENERGY_OFFSETS.values(), start=1):
        address = _METER_MODEL_ADDRESS + offset
        holding.load_raw({"holding": {address: 0, address + 1: 1000 * index}})


async def test_a_meter_counting_per_phase_gets_disabled_phase_energy_sensors(
    hass, entry, connection
):
    counting_per_phase(connection)
    runtime = await make_runtime(hass, entry, connection)

    descriptions = {
        d.key: d
        for d in entities.sensor_descriptions(runtime)
        if d.key.startswith("meter_200_TotWh")
    }

    assert set(descriptions) == {f"meter_200_{key}" for key in _PHASE_ENERGY_OFFSETS}
    assert not any(d.entity_registry_enabled_default for d in descriptions.values())
    # The capture's TotWh_SF is -2: raw 1000 is 10 Wh.
    assert descriptions["meter_200_TotWhExpPhA"].value_fn(runtime) == 10.0
    assert descriptions["meter_200_TotWhImpPhC"].value_fn(runtime) == 60.0


async def test_a_meter_reporting_no_phase_energy_gets_no_such_sensor(runtime):
    """This capture's meter reports 0, SunSpec's "not implemented" for a counter."""
    keys = {d.key for d in entities.sensor_descriptions(runtime)}

    assert not any(key.startswith("meter_200_TotWh") for key in keys)


async def test_a_single_phase_meter_gets_phase_energy_for_l1_only(
    hass, entry, connection
):
    counting_per_phase(connection)
    runtime = await make_runtime(hass, entry, connection)
    runtime.device.meters[METER_UNIT_ID] = replace(
        runtime.device.meters[METER_UNIT_ID], phases=1
    )

    keys = {
        d.key
        for d in entities.sensor_descriptions(runtime)
        if d.key.startswith("meter_200_TotWh")
    }

    assert keys == {"meter_200_TotWhExpPhA", "meter_200_TotWhImpPhA"}


async def test_a_phase_energy_sensor_already_registered_stays_on_a_zero(runtime):
    """One answer of 0 is no proof the meter stopped counting; the entity stays."""
    runtime = replace(runtime, registered_keys=frozenset({"meter_200_TotWhImpPhB"}))

    keys = {
        d.key
        for d in entities.sensor_descriptions(runtime)
        if d.key.startswith("meter_200_TotWh")
    }

    assert keys == {"meter_200_TotWhImpPhB"}


async def test_only_a_plain_sensor_reads_the_web_poll_besides_modbus(
    hass, entry, runtime
):
    """The web listener lives in FroniusSensor; any other entity would ignore it."""
    descriptions = [
        *entities.sensor_descriptions(runtime),
        *entities.number_descriptions(runtime),
        *entities.select_descriptions(runtime),
        *entities.switch_descriptions(runtime),
        *entities.button_descriptions(runtime),
    ]
    mixed = [d for d in descriptions if d.also_web]

    assert [d.key for d in mixed] == ["throttle_reason"]
    for description in mixed:
        assert type(FroniusSensor.create(runtime, entry, description)) is FroniusSensor


def _event(uuid, code, severity, viewer, started, text):
    return InverterEvent(
        uuid=uuid,
        code=code,
        label="",
        text=text,
        severity=severity,
        visible_to=viewer,
        started=started,
        ended=None,
        confirmable=False,
    )


AFCI_EVENT = _event(
    "a",
    "GEN24-1009",
    "warning",
    "service",
    1788683992,
    "AFCI-Selbsttest fehlgeschlagen",
)
POWER_LOW_EVENT = _event(
    "b", "GEN24-1175", "warning", "customer", 1790470000, "Zu wenig DC-Leistung"
)
NO_BATTERY_EVENT = _event(
    "c", "GEN24-1240", "warning", "customer", 1790000000, "Keine Batterie erkannt"
)


def with_active_events(runtime, events) -> None:
    runtime.web = SimpleNamespace(
        data=WebData(active_events=events), last_update_success=True
    )


async def test_the_leading_active_event_shows_its_text_and_the_rest_as_attributes(
    hass, entry, connection
):
    runtime = await make_runtime(hass, entry, connection)
    with_active_events(runtime, (AFCI_EVENT, POWER_LOW_EVENT, NO_BATTERY_EVENT))
    descriptions = entities.sensor_descriptions(runtime)
    leading = _description(descriptions, "active_event")
    count = _description(descriptions, "active_events")

    assert leading.value_fn(runtime) == "Zu wenig DC-Leistung"
    attributes = leading.attributes_fn(runtime)
    assert attributes["code"] == "GEN24-1175"
    assert (attributes["severity"], attributes["visible_to"]) == ("warning", "customer")
    assert attributes["since"].timestamp() == 1790470000
    assert [other["code"] for other in attributes["other_events"]] == ["GEN24-1240"]
    assert count.value_fn(runtime) == 2


async def test_a_service_event_alone_leaves_the_customer_sensors_ok(
    hass, entry, connection
):
    """The web interface shows its customer login no service event.

    The sensor showed one active since August the owner found nowhere.
    """
    runtime = await make_runtime(hass, entry, connection)
    with_active_events(runtime, (AFCI_EVENT,))
    descriptions = entities.sensor_descriptions(runtime)

    assert _description(descriptions, "active_event").value_fn(runtime) == "OK"
    assert _description(descriptions, "active_events").value_fn(runtime) == 0


async def test_the_service_sensors_show_the_rest(hass, entry, connection):
    runtime = await make_runtime(hass, entry, connection)
    with_active_events(runtime, (AFCI_EVENT, POWER_LOW_EVENT))
    descriptions = entities.sensor_descriptions(runtime)
    leading = _description(descriptions, "active_service_event")
    count = _description(descriptions, "active_service_events")

    assert leading.value_fn(runtime) == "AFCI-Selbsttest fehlgeschlagen"
    assert leading.attributes_fn(runtime)["visible_to"] == "service"
    assert leading.attributes_fn(runtime)["other_events"] == []
    assert count.value_fn(runtime) == 1


async def test_technician_and_unknown_level_events_go_to_the_service_sensors(
    hass, entry, connection
):
    """The web interface shows its customer login the customer level alone."""
    runtime = await make_runtime(hass, entry, connection)
    isolation = _event("d", "GEN24-1001", "info", "technician", 1790480000, "Iso")
    unknown = _event("e", "GEN24-9999", "warning", None, 1790490000, "Neu")
    with_active_events(runtime, (isolation, unknown))
    descriptions = entities.sensor_descriptions(runtime)

    assert _description(descriptions, "active_events").value_fn(runtime) == 0
    assert _description(descriptions, "active_service_events").value_fn(runtime) == 2


async def test_the_service_entities_start_disabled(hass, entry, connection):
    runtime = await make_runtime(hass, entry, connection)
    with_active_events(runtime, ())
    sensors = entities.sensor_descriptions(runtime)
    events = {d.key: d for d in entities.event_descriptions(runtime)}

    for key in ("active_service_event", "active_service_events"):
        assert _description(sensors, key).entity_registry_enabled_default is False
    assert events["service_event"].entity_registry_enabled_default is False
    assert events["inverter_event"].entity_registry_enabled_default is True


async def test_no_active_event_reads_ok(hass, entry, connection):
    runtime = await make_runtime(hass, entry, connection)
    with_active_events(runtime, ())
    descriptions = entities.sensor_descriptions(runtime)

    assert _description(descriptions, "active_event").value_fn(runtime) == "OK"
    assert _description(descriptions, "active_event").attributes_fn(runtime) is None
    assert _description(descriptions, "active_events").value_fn(runtime) == 0


async def test_an_unread_event_list_is_no_answer(hass, entry, connection):
    runtime = await make_runtime(hass, entry, connection)
    with_active_events(runtime, None)
    descriptions = entities.sensor_descriptions(runtime)

    for key in (
        "active_event",
        "active_events",
        "active_service_event",
        "active_service_events",
    ):
        assert _description(descriptions, key).value_fn(runtime) is None


async def test_without_the_web_poll_there_are_no_event_entities(
    hass, entry, connection
):
    runtime = await make_runtime(hass, entry, connection)

    keys = {d.key for d in entities.sensor_descriptions(runtime)}

    assert (
        not {
            "active_event",
            "active_events",
            "active_service_event",
            "active_service_events",
        }
        & keys
    )
    assert entities.event_descriptions(runtime) == []
