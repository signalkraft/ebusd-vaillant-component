"""Tests for the heat pump sensors: run data, counters, Status01 fields, status enum and faults.

Payloads are synthetic, shaped like ebusd's output for an aroTHERM plus (08.hmu.HW5103),
which has no RunDataFlowTemp/RunDataReturnTemp.
"""

import json

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.ebusd_vaillant.binary_sensor import current_errors
from custom_components.ebusd_vaillant.const import DOMAIN
from custom_components.ebusd_vaillant.discovery import (
    SENSOR_KIND_ENUM,
    SENSOR_KIND_FAULT,
    DiscoveredSensor,
    _analyze,
)

MQTT_PREFIX = "ebusd"

NO_ERRORS = {f"error{s}": {"value": None} for s in ("", "_1", "_2", "_3", "_4")}

STATUS01 = {
    "temp": {"value": 35.0},
    "temp_1": {"value": 32.0},
    "temp_2": {"value": None},
    "temp_3": {"value": None},
    "temp_4": {"value": None},
    "pumpstate": {"value": "on"},
}

HMU_MSGS: dict[str, dict] = {
    "Status01": STATUS01,
    "RunDataStatuscode": {"value": {"value": "heat_compressor_active"}},
    "RunDataCompressorSpeed": {"value": {"value": 31.5}},
    "CurrentCompressorUtil": {"value": {"value": 25.75}},
    "RunDataAirInletTemp": {"value": {"value": 5.25}},
    "RunDataBuildingCPumpPower": {"value": {"value": 66.9}},
    "BuildingCircuitFlow": {"value": {"value": 1212}},
    "RunStatsCompressorHours": {"value": {"value": 8120}},
    "RunStatsCompressorStarts": {"value": {"value": 7109}},
    "RunStatsHMUHours": {"value": {"value": 36806}},
    "RunDataHighPressure": {"value": {"value": 11.85}},
    "Currenterror": NO_ERRORS,
}


def _sensors(by_device) -> dict[str, DiscoveredSensor]:
    entities = _analyze(by_device, MQTT_PREFIX)
    return {e.key: e for e in entities if isinstance(e, DiscoveredSensor)}


# --- Discovery ---------------------------------------------------------------


def test_heat_pump_sensors_discovered():
    sensors = _sensors({"hmu": HMU_MSGS})

    assert sensors["hmu_compressor_speed"].unit == "Hz"
    assert sensors["hmu_compressor_speed"].device_class == "frequency"
    assert sensors["hmu_building_circuit_flow"].device_class == "volume_flow_rate"
    assert sensors["hmu_compressor_hours"].state_class == "total_increasing"
    assert sensors["hmu_compressor_starts"].entity_category == "diagnostic"
    assert sensors["hmu_compressor_starts"].enabled_default
    assert not sensors["hmu_operating_hours"].enabled_default
    assert not sensors["hmu_high_pressure"].enabled_default
    # HW5103 has no RunDataFlowTemp: flow/return come from Status01.
    assert sensors["hmu_flow_temperature"].topic.read_topic == "ebusd/hmu/Status01"
    assert sensors["hmu_flow_temperature"].topic.field == "temp.value"
    assert sensors["hmu_return_temperature"].topic.field == "temp_1.value"
    assert all(s.device_name == "Vaillant Heat Pump" for s in sensors.values())


def test_status_enum_and_compressor_state():
    sensors = _sensors({"hmu": HMU_MSGS})

    status = sensors["hmu_status"]
    assert status.kind == SENSOR_KIND_ENUM
    assert status.options
    assert "heat_compressor_active" in status.options
    assert "deicing_active" in status.options

    state = sensors["hmu_compressor_state"]
    assert state.kind == SENSOR_KIND_ENUM
    assert state.topic.field == "pumpstate.value"
    assert state.options == ("off", "on", "overrun", "hwc")


def test_status01_field_without_value_is_skipped():
    msgs = {"Status01": {**STATUS01, "temp_1": {"value": None}}}
    sensors = _sensors({"hmu": msgs})
    assert "hmu_flow_temperature" in sensors
    assert "hmu_return_temperature" not in sensors


def test_fault_sensor_per_device():
    sensors = _sensors({"hmu": HMU_MSGS, "ctlv2": {"Currenterror": NO_ERRORS}})
    assert sensors["hmu_fault"].kind == SENSOR_KIND_FAULT
    assert sensors["ctlv2_fault"].kind == SENSOR_KIND_FAULT
    assert sensors["ctlv2_fault"].device_name == "Vaillant Controller"


def test_current_errors():
    assert current_errors(NO_ERRORS) == []
    assert current_errors({**NO_ERRORS, "error": {"value": 1025}}) == ["1025"]
    assert current_errors("garbage") == []


# --- Home Assistant entities ---------------------------------------------------


@pytest.fixture
async def setup_entry(hass, mqtt_mock):
    entry = MockConfigEntry(domain=DOMAIN, data={"mqtt_prefix": MQTT_PREFIX})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _fire(hass, msgs: dict[str, dict], device: str = "hmu") -> None:
    # Twice: the first round discovers entities, the second sets their states.
    for _ in range(2):
        for name, payload in msgs.items():
            async_fire_mqtt_message(hass, f"{MQTT_PREFIX}/{device}/{name}", json.dumps(payload))
        await hass.async_block_till_done(wait_background_tasks=True)


def _entity_id(hass, platform: str, unique_id: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)


def _state(hass, platform: str, unique_id: str):
    entity_id = _entity_id(hass, platform, unique_id)
    assert entity_id, f"no {platform} with unique_id {unique_id}"
    return hass.states.get(entity_id)


async def test_entity_states(hass, setup_entry):
    await _fire(hass, HMU_MSGS)

    assert float(_state(hass, "sensor", "ebusd_sensor_hmu_flow_temperature").state) == 35.0
    assert float(_state(hass, "sensor", "ebusd_sensor_hmu_return_temperature").state) == 32.0
    assert float(_state(hass, "sensor", "ebusd_sensor_hmu_compressor_speed").state) == 31.5
    assert _state(hass, "sensor", "ebusd_sensor_hmu_compressor_state").state == "on"
    status = _state(hass, "sensor", "ebusd_sensor_hmu_status")
    assert status.state == "heat_compressor_active"
    assert status.attributes["device_class"] == "enum"
    starts = _state(hass, "sensor", "ebusd_sensor_hmu_compressor_starts")
    assert float(starts.state) == 7109

    fault = _state(hass, "binary_sensor", "ebusd_fault_hmu_fault")
    assert fault.state == "off"
    assert fault.attributes["errors"] == []


async def test_disabled_by_default(hass, setup_entry):
    await _fire(hass, HMU_MSGS)

    entity_id = _entity_id(hass, "sensor", "ebusd_sensor_hmu_high_pressure")
    assert entity_id
    entry = er.async_get(hass).async_get(entity_id)
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(entity_id) is None


async def test_unknown_status_code_is_shown(hass, setup_entry):
    await _fire(hass, HMU_MSGS)
    await _fire(hass, {"RunDataStatuscode": {"value": {"value": 999}}})

    status = _state(hass, "sensor", "ebusd_sensor_hmu_status")
    assert status.state == "999"
    assert "999" in status.attributes["options"]


async def test_fault_turns_on(hass, setup_entry):
    await _fire(hass, HMU_MSGS)
    await _fire(hass, {"Currenterror": {**NO_ERRORS, "error": {"value": 1025}}})

    fault = _state(hass, "binary_sensor", "ebusd_fault_hmu_fault")
    assert fault.state == "on"
    assert fault.attributes["errors"] == ["1025"]


async def test_poll_priorities(hass, setup_entry, mqtt_mock):
    mqtt_mock.async_publish.reset_mock()
    await _fire(hass, HMU_MSGS)

    primes: dict[str, str] = {}
    for c in mqtt_mock.async_publish.call_args_list:
        topic, payload = c.args[0], c.args[1]
        if topic.startswith(f"{MQTT_PREFIX}/hmu/") and str(payload).startswith("?"):
            assert topic not in primes, f"{topic} primed twice"
            primes[topic] = payload

    assert primes["ebusd/hmu/RunDataCompressorSpeed/get"] == "?1"
    assert primes["ebusd/hmu/RunDataStatuscode/get"] == "?1"
    assert primes["ebusd/hmu/Status01/get"] == "?5"
    assert primes["ebusd/hmu/Currenterror/get"] == "?5"
    assert primes["ebusd/hmu/RunStatsCompressorHours/get"] == "?5"
    # Disabled by default: not polled until a user enables it.
    assert "ebusd/hmu/RunDataHighPressure/get" not in primes
    assert "ebusd/hmu/RunStatsHMUHours/get" not in primes


async def test_enabled_sensor_is_primed(hass, setup_entry, mqtt_mock):
    await _fire(hass, HMU_MSGS)
    registry = er.async_get(hass)
    entity_id = _entity_id(hass, "sensor", "ebusd_sensor_hmu_high_pressure")
    registry.async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    mqtt_mock.async_publish.reset_mock()

    await _fire(hass, HMU_MSGS)

    published = [(c.args[0], c.args[1]) for c in mqtt_mock.async_publish.call_args_list]
    assert ("ebusd/hmu/RunDataHighPressure/get", "?1") in published
    assert float(hass.states.get(entity_id).state) == 11.85
