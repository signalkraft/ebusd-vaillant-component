"""Tests for the coordinator's requests to ebusd at startup."""

import asyncio
import json
from unittest.mock import patch

import pytest
from homeassistant.components.mqtt.const import MQTT_CONNECTION_STATE
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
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
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.prime_topic("ebusd/hmu/RunStatsFan1Hours", 5)
    assert not coordinator._pending_priorities
    mqtt_mock.async_publish.reset_mock()

    async_fire_mqtt_message(
        hass, f"{MQTT_PREFIX}/ctlv2/WaterPressure", json.dumps({"value": {"value": 1.6}})
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, False)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    async_fire_mqtt_message(hass, "ebusd/global/running", "false")
    async_fire_mqtt_message(hass, "ebusd/global/running", "true")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not _publishes(mqtt_mock)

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


@pytest.fixture
async def recovery_entry(hass, mqtt_mock, request):
    with patch(
        "custom_components.ebusd_vaillant.coordinator.mqtt.is_connected",
        return_value=getattr(request, "param", True),
    ):
        entry = await _setup(hass)
    yield entry
    if entry.entry_id in hass.data[DOMAIN]:
        await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize("outage", ["broker", "daemon", "both"])
async def test_only_daemon_restart_restores_completed_reads(
    hass, mqtt_mock, recovery_entry, outage
):
    entry = recovery_entry
    await _discover_zone_and_pressure(hass)
    mqtt_mock.async_publish.reset_mock()
    if outage != "broker":
        async_fire_mqtt_message(hass, "ebusd/global/running", "false")
    if outage != "daemon":
        async_dispatcher_send(hass, MQTT_CONNECTION_STATE, False)
        async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    await hass.async_block_till_done(wait_background_tasks=True)
    if outage != "broker":
        assert not _publishes(mqtt_mock)
        async_fire_mqtt_message(hass, "ebusd/global/running", "true")
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    async_fire_mqtt_message(hass, "ebusd/global/running", "true")
    await hass.async_block_till_done(wait_background_tasks=True)
    expected = 0 if outage == "broker" else 1
    assert _primes(mqtt_mock).count("ebusd/ctlv2/WaterPressure/get") == expected
    assert _primes(mqtt_mock).count("ebusd/ctlv2/Z1RoomTemp/get") == expected
    assert all(payload.startswith("?") for _, payload in _publishes(mqtt_mock))

    # A value arriving after a broker reconnect must not start another candidate sweep.
    await _discover_zone_and_pressure(hass)
    reads = _publishes(mqtt_mock)
    assert reads.count(("ebusd/ctlv2/YieldTotal/get", "")) == expected
    if not expected:
        assert not reads
    await hass.config_entries.async_unload(entry.entry_id)
    mqtt_mock.async_publish.reset_mock()
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, False)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not _publishes(mqtt_mock)


def _block_publishes(mqtt_mock):
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def block_read(*args, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    mqtt_mock.async_publish.side_effect = block_read
    return started, cancelled


@pytest.mark.parametrize("recovery_entry", [False], indirect=True)
async def test_interrupted_discovery_resumes_with_partial_cache(hass, mqtt_mock, recovery_entry):
    assert not _publishes(mqtt_mock)
    started, cancelled = _block_publishes(mqtt_mock)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    await asyncio.wait_for(started.wait(), timeout=2)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, False)
    await asyncio.wait_for(cancelled.wait(), timeout=2)
    mqtt_mock.async_publish.side_effect = None
    mqtt_mock.async_publish.reset_mock()
    async_fire_mqtt_message(hass, "ebusd/ctlv2/WaterPressure", '{"value":{"value":1.6}}')
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not _publishes(mqtt_mock)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert ("ebusd/720/Z3RoomTemp/get", "") in _publishes(mqtt_mock)
    assert "ebusd/ctlv2/WaterPressure/get" in _primes(mqtt_mock)


async def test_failed_priority_can_be_requested_again(hass, mqtt_mock, recovery_entry):
    entry = recovery_entry
    coordinator = hass.data[DOMAIN][entry.entry_id]
    topic = "ebusd/ctlv2/WaterPressure"
    mqtt_mock.async_publish.side_effect = HomeAssistantError("disconnected")
    coordinator.prime_topic(topic, 1)
    await hass.async_block_till_done(wait_background_tasks=True)
    mqtt_mock.async_publish.side_effect = None
    mqtt_mock.async_publish.reset_mock()
    coordinator.prime_topic(topic, 1)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _primes(mqtt_mock) == [topic + "/get"]


@pytest.mark.parametrize("uptime_first", [True, False])
async def test_daemon_restart_during_broker_outage(hass, mqtt_mock, recovery_entry, uptime_first):
    """The broker can lose the daemon's offline announcement."""
    await _discover_zone_and_pressure(hass)
    async_fire_mqtt_message(hass, "ebusd/global/uptime", "3600")
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, False)
    await hass.async_block_till_done(wait_background_tasks=True)
    mqtt_mock.async_publish.reset_mock()
    if uptime_first:
        async_fire_mqtt_message(hass, "ebusd/global/uptime", "1")
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not _publishes(mqtt_mock)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    await hass.async_block_till_done(wait_background_tasks=True)
    if not uptime_first:
        assert not _publishes(mqtt_mock)
        async_fire_mqtt_message(hass, "ebusd/global/uptime", "1")
    async_fire_mqtt_message(hass, "ebusd/global/uptime", "2")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _primes(mqtt_mock).count("ebusd/ctlv2/WaterPressure/get") == 1
    await _discover_zone_and_pressure(hass)
    assert _publishes(mqtt_mock).count(("ebusd/ctlv2/YieldTotal/get", "")) == 1


async def test_reconnect_retries_only_incomplete_candidates(hass, mqtt_mock, recovery_entry):
    await _discover_zone_and_pressure(hass)

    async def fail_one(topic, *args, **kwargs):
        if topic == "ebusd/hmu/YieldTotal/get":
            raise HomeAssistantError("disconnected")

    mqtt_mock.async_publish.side_effect = fail_one
    async_fire_mqtt_message(hass, "ebusd/hmu/Foo", "1")
    await hass.async_block_till_done(wait_background_tasks=True)
    mqtt_mock.async_publish.side_effect = None
    mqtt_mock.async_publish.reset_mock()
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, False)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    await hass.async_block_till_done(wait_background_tasks=True)
    await _discover_zone_and_pressure(hass)
    reads = _publishes(mqtt_mock)
    assert reads.count(("ebusd/hmu/YieldTotal/get", "")) == 1
    assert ("ebusd/ctlv2/YieldTotal/get", "") not in reads


@pytest.mark.parametrize("failure", ["publish", "interrupt", "offline"])
async def test_resume_only_unfinished_priorities(hass, mqtt_mock, recovery_entry, failure):
    coordinator = hass.data[DOMAIN][recovery_entry.entry_id]
    await _discover_zone_and_pressure(hass)
    topic = "ebusd/hmu/RunStatsFan1Hours"
    if failure == "publish":
        mqtt_mock.async_publish.side_effect = HomeAssistantError("disconnected")
    if failure != "offline":
        coordinator.prime_topic(topic, 5)
    if failure == "publish":
        await hass.async_block_till_done(wait_background_tasks=True)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, False)
    await hass.async_block_till_done(wait_background_tasks=True)
    mqtt_mock.async_publish.side_effect = None
    mqtt_mock.async_publish.reset_mock()
    if failure == "offline":
        coordinator.prime_topic(topic, 5)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not _publishes(mqtt_mock)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _publishes(mqtt_mock) == [(topic + "/get", "?5")]


@pytest.mark.parametrize("failure", [None, "publish", "hourly"])
async def test_retry_unfinished_schedule(hass, mqtt_mock, recovery_entry, failure):
    await _discover_zone_and_pressure(hass)
    mqtt_mock.async_publish.reset_mock()
    topic = "ebusd/ctlv2/Z1Timer_Timeframes"
    counts = {"slotcount" if not i else f"slotcount_{i}": {"value": 1} for i in range(7)}
    if failure == "publish":
        mqtt_mock.async_publish.side_effect = HomeAssistantError("disconnected")
    async_fire_mqtt_message(hass, topic, json.dumps(counts))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (topic + "/get", "") in _publishes(mqtt_mock)
    if failure == "hourly":
        started, _ = _block_publishes(mqtt_mock)
        hass.data[DOMAIN][recovery_entry.entry_id]._refresh_time_programs()
        await asyncio.wait_for(started.wait(), timeout=2)
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, False)
    await hass.async_block_till_done(wait_background_tasks=True)
    mqtt_mock.async_publish.side_effect = None
    mqtt_mock.async_publish.reset_mock()
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)
    await hass.async_block_till_done(wait_background_tasks=True)
    if failure:
        assert _publishes(mqtt_mock).count((topic + "/get", "")) == 1
    else:
        assert not _publishes(mqtt_mock)
