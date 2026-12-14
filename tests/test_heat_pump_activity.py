"""Heat pump activity from Status01.pumpstate: climate, water heater, cylinder loading."""

import json

import pytest
from homeassistant.components.climate import HVACAction
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.ebusd_vaillant.const import DOMAIN, heat_pump_activity, hwc_loading
from custom_components.ebusd_vaillant.discovery import (
    DiscoveredClimate,
    DiscoveredHwcLoading,
    DiscoveredWaterHeater,
    _analyze,
)

MQTT_PREFIX = "ebusd"


def _status01(pumpstate: str) -> dict:
    return {
        "temp": {"value": 35.0},
        "temp_1": {"value": 32.0},
        "temp_2": {"value": None},
        "temp_3": {"value": None},
        "temp_4": {"value": None},
        "pumpstate": {"value": pumpstate},
    }


def _status(code: str) -> dict:
    return {"value": {"value": code}}


CTLV2_MSGS: dict[str, dict] = {
    "Z1DayTemp": {"value": {"value": 21}},
    "Z1RoomTemp": {"value": {"value": 21.5}},
    "Z1OpMode": {"value": {"value": "auto"}},
    "HwcTempDesired": {"value": {"value": 50}},
    "HwcStorageTemp": {"value": {"value": 48}},
    "HwcOpMode": {"value": {"value": "auto"}},
}


# --- Decision logic -------------------------------------------------------------


@pytest.mark.parametrize(
    ("compressor_state", "status", "expected"),
    [
        # Without a compressor state the status code alone decides (as before).
        (None, "heat_compressor_active", (True, False)),
        (None, "cool_compressor_active", (False, True)),
        (None, "standby", (False, False)),
        # The compressor state is current; the polled status may be minutes old.
        ("on", "standby", (True, False)),
        ("off", "heat_compressor_active", (False, False)),
        ("hwc", "heat_compressor_active", (False, False)),
        ("overrun", "heat_overrun", (True, False)),
        ("overrun", "hwc_overrun", (False, False)),
        # Cooling and the backup heater come from the status code.
        ("on", "cool_compressor_active", (False, True)),
        ("off", "heat_immersion_heater_active", (True, False)),
        ("hwc", "cool_compressor_active", (False, False)),
    ],
)
def test_heat_pump_activity(compressor_state, status, expected):
    assert heat_pump_activity(compressor_state, status) == expected


@pytest.mark.parametrize(
    ("compressor_state", "status", "expected"),
    [
        ("hwc", "heat_compressor_active", True),
        ("hwc", None, True),
        ("on", "hwc_compressor_active", False),
        ("off", "hwc_overrun", False),
        ("off", "hwc_immersion_heater_active", True),
        (None, "hwc_compressor_active", True),
        (None, "heat_compressor_active", False),
        (None, None, None),
    ],
)
def test_hwc_loading(compressor_state, status, expected):
    assert hwc_loading(compressor_state, status) == expected


# --- Discovery ------------------------------------------------------------------


def _by_type(entities, cls):
    return [e for e in entities if isinstance(e, cls)]


def test_discovery_heat_pump_with_status01():
    by_device = {
        "ctlv2": CTLV2_MSGS,
        "hmu": {"RunDataStatuscode": _status("standby"), "Status01": _status01("on")},
    }
    entities = _analyze(by_device, MQTT_PREFIX)

    (climate,) = _by_type(entities, DiscoveredClimate)
    assert climate.compressor_state.read_topic == "ebusd/hmu/Status01"
    assert climate.compressor_state.field == "pumpstate.value"

    (water_heater,) = _by_type(entities, DiscoveredWaterHeater)
    assert water_heater.compressor_state == climate.compressor_state
    assert water_heater.run_data_status.read_topic == "ebusd/hmu/RunDataStatuscode"

    (loading,) = _by_type(entities, DiscoveredHwcLoading)
    assert loading.device_key == "ctlv2_hwc"
    assert loading.device_name == "Vaillant Hot Water"


def test_discovery_without_status01_uses_status_code():
    by_device = {"ctlv2": CTLV2_MSGS, "hmu": {"RunDataStatuscode": _status("standby")}}
    entities = _analyze(by_device, MQTT_PREFIX)

    (climate,) = _by_type(entities, DiscoveredClimate)
    assert climate.compressor_state is None
    (loading,) = _by_type(entities, DiscoveredHwcLoading)
    assert loading.compressor_state is None
    assert loading.run_data_status is not None


def test_boiler_pumpstate_is_not_a_compressor():
    """On a boiler, Status01.pumpstate is the heating pump: no heat pump status, not used."""
    by_device = {"ctlv2": CTLV2_MSGS, "bai": {"Status01": _status01("on")}}
    entities = _analyze(by_device, MQTT_PREFIX)

    (climate,) = _by_type(entities, DiscoveredClimate)
    assert climate.compressor_state is None
    (water_heater,) = _by_type(entities, DiscoveredWaterHeater)
    assert water_heater.compressor_state is None
    assert water_heater.run_data_status is None
    assert not _by_type(entities, DiscoveredHwcLoading)


# --- Home Assistant entities -----------------------------------------------------


@pytest.fixture
async def setup_entry(hass, mqtt_mock):
    entry = MockConfigEntry(domain=DOMAIN, data={"mqtt_prefix": MQTT_PREFIX})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _fire(hass, device: str, msgs: dict[str, dict], times: int = 1) -> None:
    for _ in range(times):
        for name, payload in msgs.items():
            async_fire_mqtt_message(hass, f"{MQTT_PREFIX}/{device}/{name}", json.dumps(payload))
        await hass.async_block_till_done(wait_background_tasks=True)


async def _setup_system(hass, status: str, pumpstate: str) -> None:
    hmu = {"RunDataStatuscode": _status(status), "Status01": _status01(pumpstate)}
    await _fire(hass, "hmu", hmu)
    await _fire(hass, "ctlv2", CTLV2_MSGS, times=2)
    await _fire(hass, "hmu", hmu)


def _climate(hass):
    (state,) = hass.states.async_all("climate")
    return state


def _water_heater(hass):
    (state,) = hass.states.async_all("water_heater")
    return state


def _loading(hass):
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, "ebusd_hwc_loading_ctlv2_hwc_loading"
    )
    assert entity_id
    return hass.states.get(entity_id)


async def test_hot_water_loading(hass, setup_entry):
    """Compressor loads the cylinder while the polled status still says heating."""
    await _setup_system(hass, "heat_compressor_active", "hwc")

    assert _climate(hass).attributes["hvac_action"] == HVACAction.IDLE
    assert _water_heater(hass).attributes["heating"] is True
    loading = _loading(hass)
    assert loading.state == "on"
    assert loading.attributes["device_class"] == "running"


async def test_compressor_heating(hass, setup_entry):
    """The compressor heats while the polled status still says standby."""
    await _setup_system(hass, "standby", "off")
    assert _climate(hass).attributes["hvac_action"] == HVACAction.IDLE

    await _fire(hass, "hmu", {"Status01": _status01("on")})

    assert _climate(hass).attributes["hvac_action"] == HVACAction.HEATING
    assert _water_heater(hass).attributes["heating"] is False
    assert _loading(hass).state == "off"


async def test_manual_heating_mode_idle_when_heat_pump_is_off(hass, setup_entry):
    """With a known heat pump state, manual heating no longer means 'heating'."""
    await _setup_system(hass, "standby", "off")
    await _fire(hass, "ctlv2", {"Z1OpMode": {"value": {"value": "day"}}})

    assert _climate(hass).state == "heat"
    assert _climate(hass).attributes["hvac_action"] == HVACAction.IDLE


async def test_water_heater_without_heat_pump_has_no_heating_attribute(hass, setup_entry):
    await _fire(hass, "ctlv2", CTLV2_MSGS, times=2)
    assert "heating" not in _water_heater(hass).attributes
