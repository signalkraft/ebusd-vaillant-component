"""Controller room sensors, VR 92 remote units, Green iQ and the noise reduction program."""

import json
from datetime import timedelta

from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
    async_fire_time_changed,
)

from custom_components.ebusd_vaillant.const import DOMAIN
from custom_components.ebusd_vaillant.discovery import (
    DiscoveredSensor,
    DiscoveredTimeProgram,
    _analyze,
)

PREFIX = "ebusd"
DEVICE = "ctlv3"


def _v(value) -> dict:
    return {"value": {"value": value}}


def _slot(start: str, end: str) -> dict:
    return {"htm": {"value": start}, "htm_1": {"value": end}}


MSGS = {
    "Z1RoomTemp": _v(21.0),
    "Z1OpMode": _v("auto"),
    "Z1ManualTemp": _v(20.0),
    "RoomTemp": _v(21.4),
    "RoomHumidity": _v(45),
    "VR92Addr1RoomTemp": _v(20.1),
    "VR92Addr1RoomHumidity": _v(50),
    # defined, but no unit at address 2
    "VR92Addr2RoomTemp": "",
    "VR92Addr2RoomHumidity": _v(None),
    "GreenIQ": _v("on"),
    "SilentTimer_Timeslots": {
        # Monday one period, the other days none
        **{f"slotcount{'_' + str(i) if i else ''}": {"value": int(i == 0)} for i in range(7)}
    },
    "SilentTimer_Monday0": _slot("22:00", "24:00"),
}


def _entities(msgs=MSGS):
    return _analyze({DEVICE: msgs}, PREFIX)


def _sensors() -> dict[str, DiscoveredSensor]:
    return {e.key: e for e in _entities() if isinstance(e, DiscoveredSensor)}


def test_controller_room_sensors():
    sensors = _sensors()
    temp = sensors[f"{DEVICE}_room_temperature"]
    assert temp.topic.read_topic == f"{PREFIX}/{DEVICE}/RoomTemp"
    assert (temp.device_class, temp.unit) == ("temperature", "°C")
    hum = sensors[f"{DEVICE}_room_humidity"]
    assert (hum.device_class, hum.unit) == ("humidity", "%")
    assert temp.device_key == DEVICE


def test_vr92_only_connected_units():
    sensors = _sensors()
    assert sensors[f"{DEVICE}_vr92_1_room_temperature"].name == "Remote 1 Room Temperature"
    assert f"{DEVICE}_vr92_1_room_humidity" in sensors
    assert not any(k.startswith(f"{DEVICE}_vr92_2") for k in sensors)


def test_green_iq_sensor():
    sensor = _sensors()[f"{DEVICE}_green_iq"]
    assert sensor.options == ("off", "on")
    assert sensor.translation_key == "green_iq"
    assert sensor.topic.write_topic is None


def test_noise_reduction_program():
    programs = [e for e in _entities() if isinstance(e, DiscoveredTimeProgram)]
    noise = next(p for p in programs if p.program == "noise_reduction")
    assert noise.name == "Noise Reduction Time Program"
    assert noise.timeframes.read_topic == f"{PREFIX}/{DEVICE}/SilentTimer_Timeslots"
    assert noise.slots["monday"][0].read_topic == f"{PREFIX}/{DEVICE}/SilentTimer_Monday0"
    assert not noise.has_temperature
    assert noise.device_key == DEVICE


def test_no_noise_program_without_timeslots():
    msgs = {k: v for k, v in MSGS.items() if k != "SilentTimer_Timeslots"}
    programs = [e for e in _entities(msgs) if isinstance(e, DiscoveredTimeProgram)]
    assert not any(p.program == "noise_reduction" for p in programs)


async def test_noise_reduction_sensor_in_hass(hass, mqtt_mock, freezer):
    entry = MockConfigEntry(domain=DOMAIN, data={"mqtt_prefix": PREFIX})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for _ in range(2):
        for name, payload in MSGS.items():
            async_fire_mqtt_message(hass, f"{PREFIX}/{DEVICE}/{name}", json.dumps(payload))
        await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=10))  # timer messages are bundled into one update
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    states = [
        s for s in hass.states.async_all("sensor") if "noise_reduction_time_program" in s.entity_id
    ]
    assert len(states) == 1, [s.entity_id for s in hass.states.async_all("sensor")]
    assert states[0].attributes["schedule"]["monday"] == [{"start": "22:00", "end": "24:00"}]
    # read-only: no editor entities
    assert not [
        s
        for s in hass.states.async_all()
        if "noise_reduction" in s.entity_id and not s.entity_id.startswith("sensor.")
    ]
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
