"""Quick veto, away and hot water boost services."""

import pytest
import voluptuous as vol
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant.common import MockConfigEntry

from custom_components.ebusd_vaillant.const import DOMAIN
from tests.test_zone_status import DEVICE, OLD, PREFIX, _fire, _state, _v


@pytest.fixture
async def setup_entry(hass, mqtt_mock):
    entry = MockConfigEntry(domain=DOMAIN, data={"mqtt_prefix": PREFIX})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


HWC = {
    "HwcOpMode": _v("auto"),
    "HwcTempDesired": _v(55),
    "HwcStorageTemp": _v(53),
    "HwcSFMode": _v("auto"),
    "HwcHolidayStartPeriod": _v("01.01.2015"),
    "HwcHolidayEndPeriod": _v("01.01.2015"),
}


def _sets(mqtt_client_mock) -> dict[str, str]:
    calls = mqtt_client_mock.publish.call_args_list
    return {c.args[0]: c.args[1] for c in calls if c.args[0].endswith("/set")}


async def _call(hass, service, entity_id, **data):
    await hass.services.async_call(DOMAIN, service, {"entity_id": entity_id, **data}, blocking=True)


async def test_set_quick_veto_with_duration(hass, setup_entry, mqtt_client_mock):
    await _fire(hass, {**OLD, "Z1SFMode": _v("auto")})
    mqtt_client_mock.publish.reset_mock()
    await _call(
        hass,
        "set_quick_veto",
        _state(hass, "climate").entity_id,
        temperature=22.5,
        duration_hours=1.5,
    )
    assert _sets(mqtt_client_mock) == {
        f"{PREFIX}/{DEVICE}/Z1QuickVetoTemp/set": "22.5",
        f"{PREFIX}/{DEVICE}/Z1QuickVetoDuration/set": "1.5",
    }


async def test_set_quick_veto_default_duration(hass, setup_entry, mqtt_client_mock):
    await _fire(hass, OLD)
    mqtt_client_mock.publish.reset_mock()
    await _call(hass, "set_quick_veto", _state(hass, "climate").entity_id, temperature=22)
    assert _sets(mqtt_client_mock)[f"{PREFIX}/{DEVICE}/Z1QuickVetoDuration/set"] == "3"


async def test_set_quick_veto_rejects_long_duration(hass, setup_entry):
    await _fire(hass, OLD)
    with pytest.raises(vol.Invalid):
        await _call(
            hass,
            "set_quick_veto",
            _state(hass, "climate").entity_id,
            temperature=22,
            duration_hours=13,
        )


async def test_cancel_quick_veto(hass, setup_entry, mqtt_client_mock):
    await _fire(hass, {**OLD, "Z1SFMode": _v("veto")})
    mqtt_client_mock.publish.reset_mock()
    await _call(hass, "cancel_quick_veto", _state(hass, "climate").entity_id)
    assert _sets(mqtt_client_mock) == {f"{PREFIX}/{DEVICE}/Z1SFMode/set": "auto"}


async def test_set_and_cancel_away_zone(hass, setup_entry, mqtt_client_mock):
    await _fire(hass, OLD)
    entity_id = _state(hass, "climate").entity_id
    mqtt_client_mock.publish.reset_mock()
    await _call(hass, "set_away", entity_id, start_date="2026-12-24", end_date="2027-01-02")
    assert _sets(mqtt_client_mock) == {
        f"{PREFIX}/{DEVICE}/Z1HolidayStartPeriod/set": "24.12.2026",
        f"{PREFIX}/{DEVICE}/Z1HolidayEndPeriod/set": "02.01.2027",
    }
    mqtt_client_mock.publish.reset_mock()
    await _call(hass, "cancel_away", entity_id)
    assert _sets(mqtt_client_mock) == {
        f"{PREFIX}/{DEVICE}/Z1HolidayStartPeriod/set": "01.01.2015",
        f"{PREFIX}/{DEVICE}/Z1HolidayEndPeriod/set": "01.01.2015",
    }


async def test_set_away_rejects_reversed_dates(hass, setup_entry):
    await _fire(hass, OLD)
    with pytest.raises(vol.Invalid):
        await _call(
            hass,
            "set_away",
            _state(hass, "climate").entity_id,
            start_date="2027-01-02",
            end_date="2026-12-24",
        )


async def test_water_heater_away_and_boost(hass, setup_entry, mqtt_client_mock):
    await _fire(hass, {**OLD, **HWC})
    entity_id = _state(hass, "water_heater").entity_id
    mqtt_client_mock.publish.reset_mock()
    await _call(hass, "set_away", entity_id, start_date="2026-12-24", end_date="2027-01-02")
    await _call(hass, "hot_water_boost", entity_id)
    assert _sets(mqtt_client_mock) == {
        f"{PREFIX}/{DEVICE}/HwcHolidayStartPeriod/set": "24.12.2026",
        f"{PREFIX}/{DEVICE}/HwcHolidayEndPeriod/set": "02.01.2027",
        f"{PREFIX}/{DEVICE}/HwcSFMode/set": "load",
    }
    mqtt_client_mock.publish.reset_mock()
    await _call(hass, "hot_water_boost", entity_id, enable=False)
    assert _sets(mqtt_client_mock) == {f"{PREFIX}/{DEVICE}/HwcSFMode/set": "auto"}


async def test_unsupported_entity_rejected(hass, setup_entry):
    await _fire(hass, {**OLD, **HWC})
    with pytest.raises(ServiceValidationError):
        await _call(hass, "hot_water_boost", _state(hass, "climate").entity_id)
