"""Z{n}Status, the effective target (Z{n}ActualRoomTempDesired / Z{n}TempDesired)
and controllers that leave Z{n}DayTemp empty (issue #20)."""

import json

import pytest
from homeassistant.components.climate import PRESET_AWAY, PRESET_BOOST, PRESET_NONE, HVACAction
from pytest_homeassistant.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.ebusd_vaillant.const import DOMAIN
from custom_components.ebusd_vaillant.discovery import DiscoveredClimate, _analyze
from tests.conftest import DATA_DIR, load_data_file

PREFIX = "ebusd"
DEVICE = "ctlv2"


def _v(value) -> dict:
    return {"value": {"value": value}}


# Newer definitions: single target (no cooling), Z1Status and Z1TempDesired.
BASE = {
    "Z1ManualTemp": _v(20.0),
    "Z1RoomTemp": _v(21.0),
    "Z1TempDesired": _v(19.5),
    "Z1Status": _v("auto"),
    "Z1QuickVetoTemp": _v(22.0),
    "Z1QuickVetoDuration": _v(3),
    "Z1QuickVetoEndDate": _v("01.01.2015"),
    "Z1QuickVetoEndTime": _v("00:00:00"),
    "Z1HolidayStartPeriod": _v("01.01.2015"),
    "Z1HolidayEndPeriod": _v("01.01.2015"),
    "Hc1CoolingEnabled": _v("off"),
    "Z1OpMode": _v("auto"),
}


@pytest.fixture
async def setup_entry(hass, mqtt_mock):
    entry = MockConfigEntry(domain=DOMAIN, data={"mqtt_prefix": PREFIX})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def _fire(hass, msgs: dict, device: str = DEVICE) -> None:
    """Twice: the first pass discovers, the second updates the entities."""
    for _ in range(2):
        for name, payload in msgs.items():
            async_fire_mqtt_message(hass, f"{PREFIX}/{device}/{name}", json.dumps(payload))
        await hass.async_block_till_done()


def _state(hass, domain: str, suffix: str = ""):
    states = [s for s in hass.states.async_all(domain) if s.entity_id.endswith(suffix)]
    assert len(states) == 1, [s.entity_id for s in states]
    return states[0]


def _zone(msgs: dict) -> DiscoveredClimate:
    entities = _analyze({DEVICE: msgs}, PREFIX)
    return next(e for e in entities if isinstance(e, DiscoveredClimate))


def test_discovery_status_and_effective_target():
    zone = _zone(BASE)
    assert zone.has_zone_status
    assert zone.zone_status.read_topic == f"{PREFIX}/{DEVICE}/Z1Status"
    assert zone.effective_target.read_topic == f"{PREFIX}/{DEVICE}/Z1TempDesired"
    assert zone.target_temperature.read_topic == f"{PREFIX}/{DEVICE}/Z1ManualTemp"


def test_discovery_without_status_keeps_canonical_topic():
    msgs = {k: v for k, v in BASE.items() if k != "Z1Status"}
    zone = _zone(msgs)
    assert not zone.has_zone_status
    assert zone.zone_status.read_topic == f"{PREFIX}/{DEVICE}/Z1Status"


def test_empty_day_temp_uses_effective_target():
    """Issue #20: no Z1DayTemp, the zone still gets a target (low end of the range)."""
    prefix, by_device = load_data_file(DATA_DIR / "basv3_empty_daytemp.yml")
    zone = next(e for e in _analyze(by_device, prefix) if isinstance(e, DiscoveredClimate))
    assert zone.target_temperature_low.read_topic == "ebusd/basv/Z1ActualRoomTempDesired"
    assert zone.target_temperature_high.read_topic == "ebusd/basv/Z1CoolingTemp"


async def test_effective_target_shown(hass, setup_entry):
    await _fire(hass, BASE)
    state = _state(hass, "climate")
    assert state.attributes["temperature"] == 19.5
    assert state.attributes["zone_status"] == "auto"
    assert state.attributes["preset_mode"] == PRESET_NONE


@pytest.mark.parametrize(
    ("status", "preset", "boost", "away"),
    [
        ("veto", PRESET_BOOST, "on", "off"),
        ("holidayaway", PRESET_AWAY, "off", "on"),
        ("auto", PRESET_NONE, "off", "off"),
    ],
)
async def test_status_decides_presets(hass, setup_entry, status, preset, boost, away):
    # Dates that say otherwise: a stale future veto end and a current holiday.
    msgs = {
        **BASE,
        "Z1QuickVetoEndDate": _v("01.01.2099"),
        "Z1QuickVetoEndTime": _v("12:00:00"),
        "Z1HolidayStartPeriod": _v("01.01.2020"),
        "Z1HolidayEndPeriod": _v("01.01.2099"),
        "Z1Status": _v(status),
    }
    await _fire(hass, msgs)
    assert _state(hass, "climate").attributes["preset_mode"] == preset
    assert _state(hass, "switch", "quick_veto").state == boost
    assert _state(hass, "switch", "zone_1_away_mode").state == away


async def test_unknown_status_falls_back_to_dates(hass, setup_entry):
    msgs = {
        **BASE,
        "Z1QuickVetoEndDate": _v("01.01.2099"),
        "Z1QuickVetoEndTime": _v("12:00:00"),
        "Z1Status": _v("party"),
    }
    await _fire(hass, msgs)
    state = _state(hass, "climate")
    assert state.attributes["preset_mode"] == PRESET_BOOST
    assert "zone_status" not in state.attributes


@pytest.mark.parametrize("status", ["off", "ventilation"])
async def test_paused_zone(hass, setup_entry, status):
    await _fire(hass, {**BASE, "Z1Status": _v(status)})
    state = _state(hass, "climate")
    # The effective target is not shown while the zone is paused.
    assert state.attributes["temperature"] == 20.0
    assert state.attributes["hvac_action"] == HVACAction.IDLE


async def test_quick_veto_reads_back_zone(hass, setup_entry, mqtt_client_mock):
    await _fire(hass, BASE)
    mqtt_client_mock.publish.reset_mock()
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": _state(hass, "climate").entity_id, "temperature": 23},
        blocking=True,
    )
    published = {c.args[0]: c.args[1] for c in mqtt_client_mock.publish.call_args_list}
    assert published[f"{PREFIX}/{DEVICE}/Z1QuickVetoTemp/set"] == "23.0"
    assert f"{PREFIX}/{DEVICE}/Z1Status/get" in published
    assert f"{PREFIX}/{DEVICE}/Z1TempDesired/get" in published


async def test_issue_20_zone(hass, setup_entry):
    prefix, by_device = load_data_file(DATA_DIR / "basv3_empty_daytemp.yml")
    await _fire(hass, by_device["basv"], device="basv")
    state = _state(hass, "climate", "zone_1")
    assert state.attributes["target_temp_low"] == 15
    assert state.attributes["target_temp_high"] == 24
    assert state.attributes["effective_target_temperature"] == 15


# Older definitions: no Z1Status, but Z1SFMode (auto/veto/...).
OLD = {
    "Z1DayTemp": _v(21.0),
    "Z1RoomTemp": _v(21.0),
    "Z1ActualRoomTempDesired": _v(21.0),
    "Z1QuickVetoTemp": _v(22.0),
    "Z1QuickVetoDuration": _v(3),
    # Left behind by a quick veto that was ended early.
    "Z1QuickVetoEndDate": _v("01.01.2099"),
    "Z1QuickVetoEndTime": _v("12:00:00"),
    "Z1HolidayStartPeriod": _v("01.01.2015"),
    "Z1HolidayEndPeriod": _v("01.01.2015"),
    "Hc1CoolingEnabled": _v("off"),
    "Z1OpMode": _v("auto"),
}


@pytest.mark.parametrize(
    ("sf_mode", "preset", "switch"), [("auto", PRESET_NONE, "off"), ("veto", PRESET_BOOST, "on")]
)
async def test_sf_mode_decides_boost(hass, setup_entry, sf_mode, preset, switch):
    await _fire(hass, {**OLD, "Z1SFMode": _v(sf_mode)})
    assert _state(hass, "climate").attributes["preset_mode"] == preset
    assert _state(hass, "switch", "quick_veto").state == switch


async def test_cancel_boost_writes_sf_mode(hass, setup_entry, mqtt_client_mock):
    await _fire(hass, {**OLD, "Z1SFMode": _v("veto")})
    entity_id = _state(hass, "climate").entity_id
    mqtt_client_mock.publish.reset_mock()
    await hass.services.async_call(
        "climate",
        "set_preset_mode",
        {"entity_id": entity_id, "preset_mode": PRESET_NONE},
        blocking=True,
    )
    published = {c.args[0]: c.args[1] for c in mqtt_client_mock.publish.call_args_list}
    assert published[f"{PREFIX}/{DEVICE}/Z1SFMode/set"] == "auto"
    assert f"{PREFIX}/{DEVICE}/Z1QuickVetoDuration/set" not in published
    assert f"{PREFIX}/{DEVICE}/Z1QuickVetoEndDate/get" in published


async def test_quick_veto_switch_off_writes_sf_mode(hass, setup_entry, mqtt_client_mock):
    await _fire(hass, {**OLD, "Z1SFMode": _v("veto")})
    mqtt_client_mock.publish.reset_mock()
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": _state(hass, "switch", "quick_veto").entity_id},
        blocking=True,
    )
    calls = mqtt_client_mock.publish.call_args_list
    published = {c.args[0]: c.args[1] for c in calls if c.args[0].endswith("/set")}
    assert published == {f"{PREFIX}/{DEVICE}/Z1SFMode/set": "auto"}


@pytest.mark.parametrize(("sf_mode", "shown"), [("auto", False), ("veto", True)])
async def test_quick_veto_end_hidden_without_veto(hass, setup_entry, sf_mode, shown):
    await _fire(hass, {**OLD, "Z1SFMode": _v(sf_mode)})
    state = _state(hass, "datetime", "quick_veto_end").state
    assert (state not in ("unknown", "unavailable")) is shown


async def test_holiday_date_written_as_local_date(hass, setup_entry, mqtt_client_mock):
    """Local midnight is the previous day in UTC: the controller gets the local date."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    await _fire(hass, OLD)
    entity_id = _state(hass, "datetime", "zone_1_holiday_start").entity_id
    mqtt_client_mock.publish.reset_mock()
    await hass.services.async_call(
        "datetime",
        "set_value",
        {"entity_id": entity_id, "datetime": "2026-12-20 00:00:00"},
        blocking=True,
    )
    published = {c.args[0]: c.args[1] for c in mqtt_client_mock.publish.call_args_list}
    assert published[f"{PREFIX}/{DEVICE}/Z1HolidayStartPeriod/set"] == "20.12.2026"


@pytest.mark.parametrize("manual_first", [False, True])
async def test_manual_target_discovery_order(hass, setup_entry, manual_first):
    """The effective target can initially serve as the manual target too."""
    await _fire(hass, {"Z1RoomTemp": _v(20), "Z1OpMode": _v("auto"), "Z1Status": _v("auto")})
    targets = [("Z1TempDesired", 19), ("Z1ManualTemp", 21)]
    for name, value in reversed(targets) if manual_first else targets:
        async_fire_mqtt_message(hass, f"{PREFIX}/{DEVICE}/{name}", json.dumps(_v(value)))
        await hass.async_block_till_done()

    def target():
        return _state(hass, "climate").attributes["temperature"]

    assert target() == 19
    await _fire(hass, {"Z1TempDesired": _v(18)})
    assert target() == 18
    await _fire(hass, {"Z1TempDesired": _v(0)})
    assert target() == 21
    await _fire(hass, {"Z1ManualTemp": _v(22)})
    assert target() == 22
