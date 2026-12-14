"""Tests for the coordinator's requests to ebusd at startup."""

import json

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.ebusd_vaillant.const import CONF_PRIME_VALUES, DOMAIN
from custom_components.ebusd_vaillant.discovery import discovery_candidate_topics

MQTT_PREFIX = "ebusd"

# Messages nothing requested before discovery read every candidate,
# so their entities went missing after ebusd restarted.
ONLY_REQUESTED_BY_CANDIDATES = [
    "PrEnergySumHc",
    "PrEnergySumHwc",
    "YieldTotal",
    "SolarYieldTotal",
    "HwcSFMode",
]


def _publishes(mqtt_mock) -> list[tuple[str, str]]:
    result = []
    for c in mqtt_mock.async_publish.call_args_list:
        payload = c.args[1]
        result.append((c.args[0], payload.decode() if isinstance(payload, bytes) else payload))
    return result


async def _setup(hass, options: dict | None = None) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data={"mqtt_prefix": MQTT_PREFIX}, options=options or {})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def test_candidates_cover_all_discovered_messages():
    topics = discovery_candidate_topics(max_zones=2)
    for name in ONLY_REQUESTED_BY_CANDIDATES:
        assert name in topics
    assert "Z2OpMode" in topics
    assert "Z3OpMode" not in topics
    assert len(topics) == len(set(topics))


async def test_first_message_reads_every_candidate_once(hass, mqtt_mock):
    entry = await _setup(hass)
    mqtt_mock.async_publish.reset_mock()

    for _ in range(2):
        async_fire_mqtt_message(
            hass, f"{MQTT_PREFIX}/ctlv2/WaterPressure", json.dumps({"value": {"value": 1.6}})
        )
        await hass.async_block_till_done(wait_background_tasks=True)

    reads = [t for t, p in _publishes(mqtt_mock) if p == "" and t.startswith("ebusd/ctlv2/")]
    for name in ONLY_REQUESTED_BY_CANDIDATES:
        assert f"{MQTT_PREFIX}/ctlv2/{name}/get" in reads
    assert len(reads) == len(set(reads))

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize("device", ["global", "broadcast", "scan.08"])
async def test_meta_devices_are_not_read(hass, mqtt_mock, device):
    entry = await _setup(hass)
    mqtt_mock.async_publish.reset_mock()

    async_fire_mqtt_message(hass, f"{MQTT_PREFIX}/{device}/foo", json.dumps({"value": 1}))
    await hass.async_block_till_done(wait_background_tasks=True)

    assert not [t for t, p in _publishes(mqtt_mock) if p == ""]

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_no_reads_when_priming_disabled(hass, mqtt_mock):
    entry = await _setup(hass, {CONF_PRIME_VALUES: False})
    mqtt_mock.async_publish.reset_mock()

    async_fire_mqtt_message(
        hass, f"{MQTT_PREFIX}/ctlv2/WaterPressure", json.dumps({"value": {"value": 1.6}})
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert not [t for t, p in _publishes(mqtt_mock) if p == ""]

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


def _primes(mqtt_mock) -> list[str]:
    return [t for t, p in _publishes(mqtt_mock) if p == "?1"]


async def _discover_zone_and_pressure(hass) -> None:
    """Fire messages one by one, so the entity set changes several times."""
    for name, value in [
        ("WaterPressure", 1.6),
        ("Z1OpMode", "auto"),
        ("Z1RoomTemp", 21.0),
        ("DisplayedOutsideTemp", 3.0),
    ]:
        async_fire_mqtt_message(
            hass, f"{MQTT_PREFIX}/ctlv2/{name}", json.dumps({"value": {"value": value}})
        )
        await hass.async_block_till_done(wait_background_tasks=True)


async def test_each_value_is_primed_once(hass, mqtt_mock):
    entry = await _setup(hass)
    mqtt_mock.async_publish.reset_mock()

    await _discover_zone_and_pressure(hass)

    primes = _primes(mqtt_mock)
    assert f"{MQTT_PREFIX}/ctlv2/WaterPressure/get" in primes
    assert f"{MQTT_PREFIX}/ctlv2/Z1RoomTemp/get" in primes
    entity_primes = [t for t in primes if t.startswith(f"{MQTT_PREFIX}/ctlv2/")]
    assert len(entity_primes) == len(set(entity_primes))

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_ebusd_restart_primes_again(hass, mqtt_mock):
    entry = await _setup(hass)
    async_fire_mqtt_message(hass, f"{MQTT_PREFIX}/global/uptime", "5000")
    await _discover_zone_and_pressure(hass)

    # Uptime keeps growing: nothing to do.
    mqtt_mock.async_publish.reset_mock()
    async_fire_mqtt_message(hass, f"{MQTT_PREFIX}/global/uptime", "5060")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not _publishes(mqtt_mock)

    # Uptime starts again from zero: ebusd restarted and forgot the poll priorities.
    async_fire_mqtt_message(hass, f"{MQTT_PREFIX}/global/uptime", "12")
    await hass.async_block_till_done(wait_background_tasks=True)
    primes = _primes(mqtt_mock)
    assert f"{MQTT_PREFIX}/ctlv2/WaterPressure/get" in primes
    assert f"{MQTT_PREFIX}/ctlv2/Z1RoomTemp/get" in primes
    assert len(primes) == len(set(primes))

    # The next message of a known device reads its candidates again.
    mqtt_mock.async_publish.reset_mock()
    async_fire_mqtt_message(
        hass, f"{MQTT_PREFIX}/ctlv2/WaterPressure", json.dumps({"value": {"value": 1.7}})
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    reads = [t for t, p in _publishes(mqtt_mock) if p == ""]
    assert f"{MQTT_PREFIX}/ctlv2/YieldTotal/get" in reads

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_discovery_sets_no_poll_priority(hass, mqtt_mock):
    """Startup discovery only reads: a poll priority would poll messages of unused zones."""
    mqtt_mock.async_publish.reset_mock()
    entry = await _setup(hass)

    gets = [(t, p) for t, p in _publishes(mqtt_mock) if t.endswith("/get")]
    assert f"{MQTT_PREFIX}/ctlv2/Z4OpMode/get" in [t for t, _ in gets]
    assert not _primes(mqtt_mock)

    # An unexpected circuit name is read the same way.
    async_fire_mqtt_message(hass, f"{MQTT_PREFIX}/ctlv9/Foo", json.dumps({"value": {"value": 1}}))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert f"{MQTT_PREFIX}/ctlv9/Z1OpMode/get" in [t for t, _ in _publishes(mqtt_mock)]
    assert not _primes(mqtt_mock)

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
