"""Persistent MQTT listener that discovers ebusd entities as topics appear."""

from __future__ import annotations

import json
import logging
from asyncio import Task
from collections.abc import Callable, Iterable
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval

from .const import (
    _DISCOVERY_TOPICS_COOLING,
    _DISCOVERY_TOPICS_HC,
    _DISCOVERY_TOPICS_HWC,
    _DISCOVERY_TOPICS_PRESSURE,
    _DISCOVERY_TOPICS_SENSORS,
    _DISCOVERY_TOPICS_ZONE,
    _DISCOVERY_TOPICS_ZONE_COOLING,
    _DISCOVERY_TOPICS_ZONE_SENSORS,
    CONF_COOLING,
    CONF_MAX_ZONES,
    CONF_PRIME_VALUES,
    CONF_ZONES_WITH_TEMP_ONLY,
    DEFAULT_COOLING,
    DEFAULT_MANUFACTURER,
    DEFAULT_MAX_ZONES,
    DEFAULT_PRIME_VALUES,
    DEFAULT_ZONES_WITH_TEMP_ONLY,
    DISCOVERY_DEVICE_NAMES,
    META_DEVICE_NAMES,
    POLL_PRIORITY_LIVE,
    POLL_PRIORITY_SLOW,
    TIME_PROGRAM_REFRESH_HOURS,
)
from .discovery import (
    DiscoveredClimate,
    DiscoveredCoolTempLimit,
    DiscoveredFlowTempRange,
    DiscoveredHwcLoading,
    DiscoveredSensor,
    DiscoveredTimeProgram,
    DiscoveredWaterHeater,
    TopicConfig,
    _analyze,
    _get,
    discover_manufacturer,
    discovery_candidate_topics,
)
from .writes import WriteGuard

if TYPE_CHECKING:
    from .time_program_editor import TimeProgramEditor

_LOGGER = logging.getLogger(__name__)

DiscoveredEntity = (
    DiscoveredClimate
    | DiscoveredWaterHeater
    | DiscoveredSensor
    | DiscoveredHwcLoading
    | DiscoveredFlowTempRange
    | DiscoveredCoolTempLimit
    | DiscoveredTimeProgram
)


def _entity_sig(e: DiscoveredEntity) -> tuple:
    """Return a signature tuple that changes when an entity gains new topic configuration."""
    if isinstance(e, DiscoveredClimate):
        return (
            e.name,
            e.target_temperature is not None,
            e.target_temperature_high is not None,
            e.target_temperature_low is not None,
            e.holiday_start_time is not None,
            e.holiday_end_time is not None,
            e.run_data_status is not None,
            e.compressor_state is not None,
            e.hc_status is not None,
            e.mode_cooling is not None,
            e.cooling_start is not None,
            e.cooling_end is not None,
            e.cooling,
            e.mode_vocab,
            e.has_zone_status,
            e.effective_target is not None,
            e.sf_mode is not None,
        )
    if isinstance(e, DiscoveredWaterHeater):
        return (
            e.name,
            e.holiday_start is not None,
            e.holiday_end is not None,
            e.holiday_start_time is not None,
            e.holiday_end_time is not None,
            e.sf_mode is not None,
            e.run_data_status is not None,
            e.compressor_state is not None,
            e.mode_vocab,
        )
    if isinstance(e, DiscoveredHwcLoading):
        return (e.key, e.run_data_status is not None, e.compressor_state is not None)
    if isinstance(e, DiscoveredSensor):
        # Several devices can have a sensor of the same name (e.g. Fault).
        return (e.key, e.name)
    if isinstance(e, DiscoveredTimeProgram):
        return (e.key, e.name, e.timeframes.read_topic, e.device_key)
    return (e.name,)


Listener = Callable[[list[DiscoveredEntity]], None]


class EbusdCoordinator:
    """Subscribes to ebusd/# and notifies listeners whenever new entities are discovered."""

    def __init__(
        self, hass: HomeAssistant, prefix: str, display_name: str, entry: ConfigEntry
    ) -> None:
        self._hass = hass
        self._prefix = prefix
        self._display_name = display_name
        self._entry = entry
        self._by_device: dict[str, dict[str, Any]] = {}
        self._listeners: list[Listener] = []
        self._known_entity_sigs: frozenset[tuple] = frozenset()
        self._unsub: Callable | None = None
        self._bg_tasks: set[Task] = set()
        self._mqtt_connected = False
        self._running = True  # Some installations never publish global/running.
        self._discovery_done = False
        self._stopping: bool = False
        self._primed_devices: set[str] = set()
        # False until the circuit's candidate sweep finishes successfully.
        self._candidate_sweeps: dict[str, bool] = {}
        # Topics that already got their poll priority. ebusd keeps it until it
        # restarts, and every ?1 makes ebusd read the message right away.
        self._primed_topics: dict[str, int] = {}
        # Keep unfinished requests across cancellation, including optional sensors.
        self._pending_priorities: dict[str, int] = {}
        self._writes = WriteGuard(hass)
        self._ebusd_uptime: float | None = None
        # Time program key -> editor, shared by its sensor/select/number/time entities
        self.time_program_editors: dict[str, TimeProgramEditor] = {}
        # Time programs whose messages were read since ebusd (re)started.
        self._time_programs_read: dict[str, bool] = {}
        self._unsub_refresh: Callable | None = None

    async def async_start(self) -> None:
        self._unsub = await mqtt.async_subscribe(
            self._hass, f"{self._prefix}/#", self._handle_message
        )
        _LOGGER.debug("ebusd coordinator: listening on %s/#", self._prefix)
        if self._entry.options.get(CONF_PRIME_VALUES, DEFAULT_PRIME_VALUES):
            self._entry.async_on_unload(
                mqtt.async_subscribe_connection_status(self._hass, self._connection_changed)
            )
            self._connection_changed(mqtt.is_connected(self._hass))
        self._unsub_refresh = async_track_time_interval(
            self._hass,
            self._refresh_time_programs,
            timedelta(hours=TIME_PROGRAM_REFRESH_HOURS),
            cancel_on_shutdown=True,
        )

    def _discovery_topics(self, device: str, max_zones: int) -> list[str]:
        """Return the minimal discovery topics for one ebusd device."""
        return [
            *[f"{self._prefix}/{device}/{t}" for t in _DISCOVERY_TOPICS_HWC],
            *[f"{self._prefix}/{device}/{t}" for t in _DISCOVERY_TOPICS_PRESSURE],
            *[f"{self._prefix}/{device}/{t}" for t in _DISCOVERY_TOPICS_SENSORS],
            *[
                f"{self._prefix}/{device}/{t.format(n=z)}"
                for z in range(1, max_zones + 1)
                for t in _DISCOVERY_TOPICS_ZONE
            ],
            *[
                f"{self._prefix}/{device}/{t.format(n=z)}"
                for z in range(1, max_zones + 1)
                for t in _DISCOVERY_TOPICS_ZONE_SENSORS
            ],
            *[
                f"{self._prefix}/{device}/{t.format(n=z)}"
                for z in range(1, max_zones + 1)
                for t in _DISCOVERY_TOPICS_ZONE_COOLING
            ],
            *[f"{self._prefix}/{device}/{t}" for t in _DISCOVERY_TOPICS_COOLING],
            *[
                f"{self._prefix}/{device}/{t.format(n=hc)}"
                for hc in range(1, max_zones + 1)
                for t in _DISCOVERY_TOPICS_HC
            ],
        ]

    async def _prime_device(self, device: str) -> None:
        """Prime one device, used when ebusd publishes under an unexpected name."""
        max_zones = self._entry.options.get(CONF_MAX_ZONES, DEFAULT_MAX_ZONES)
        for topic in self._discovery_topics(device, max_zones):
            await self._publish_read(topic)

    def _schedule_candidates(self, device: str) -> None:
        self._candidate_sweeps[device] = False
        self._schedule_task(self._read_candidates(device), f"ebusd read candidates {device}")

    async def _read_candidates(self, device: str) -> None:
        """Ask ebusd once for every message discovery can use on *device*.

        A plain read (empty payload), not a poll priority: unknown messages are
        ignored by ebusd, and the messages of discovered entities get their poll
        priority from _prime_values() afterwards.
        """
        max_zones = self._entry.options.get(CONF_MAX_ZONES, DEFAULT_MAX_ZONES)
        topics = discovery_candidate_topics(max_zones)
        _LOGGER.debug("Reading %d discovery candidates for %s", len(topics), device)
        self._candidate_sweeps[device] = await self._read_batch(
            f"{self._prefix}/{device}/{name}" for name in topics
        )

    async def _discovery_prime(self) -> None:
        """Read minimal discovery topics for common device names once.

        Triggers ebusd to publish the few values needed for _analyze() to
        discover entities.  Unknown devices/topics are silently ignored.
        A plain read, not a poll priority: that would make ebusd poll messages
        of zones and circuits that don't exist.  Once entities are discovered,
        _prime_values() gives their messages a poll priority.
        """
        max_zones = self._entry.options.get(CONF_MAX_ZONES, DEFAULT_MAX_ZONES)
        topics: list[str] = []
        for dev in DISCOVERY_DEVICE_NAMES:
            self._primed_devices.add(dev)
            topics.extend(self._discovery_topics(dev, max_zones))
        _LOGGER.info("Priming discovery: sending %d get requests", len(topics))
        self._discovery_done = await self._read_batch(topics)

    async def _read_batch(self, topics: Iterable[str]) -> bool:
        complete = True
        for topic in topics:
            if not await self._publish_read(topic):
                complete = False
        return complete

    async def async_write_setpoint(
        self, topic_cfg: TopicConfig, payload: str, skip_unchanged: bool = True
    ) -> None:
        """Write a setpoint through the EEPROM write guard (see writes.py)."""
        if topic_cfg.write_topic is None:
            return
        current = self.get_current_value(topic_cfg) if skip_unchanged else None
        await self._writes.async_write(topic_cfg.write_topic, payload, current)

    def async_stop(self) -> None:
        self._writes.async_stop()
        self._stopping = True
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._unsub_refresh:
            self._unsub_refresh()
            self._unsub_refresh = None
        self._cancel_reads()

    def _cancel_reads(self) -> None:
        for task in self._bg_tasks:
            task.cancel()
        self._bg_tasks.clear()

    def _schedule_task(self, coro, name: str) -> None:
        task = self._hass.async_create_background_task(coro, name)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    @property
    def manufacturer(self) -> str:
        """Return the discovered manufacturer name, or the default fallback."""
        return discover_manufacturer(self._by_device) or DEFAULT_MANUFACTURER

    @property
    def mqtt_values(self) -> dict[str, dict[str, Any]]:
        return dict(self._by_device)

    @property
    def polled_topics(self) -> dict[str, int]:
        """Topics ebusd was asked to poll, with their priority."""
        return dict(self._primed_topics)

    def discovered_entities(self) -> list[DiscoveredEntity]:
        """The entities discovery currently finds in the cached values."""
        return self._analyze()

    def get_current_value(self, topic_cfg: TopicConfig) -> Any:
        """Return the cached value for a topic config, or None if not yet received."""
        parts = topic_cfg.read_topic.split("/")
        if len(parts) < 3:
            return None
        device, msg = parts[1], parts[2]
        payload = self._by_device.get(device, {}).get(msg)
        return _get(payload, topic_cfg.field)

    def add_listener(self, listener: Listener) -> None:
        """Register a listener. Fires immediately with current state, then on each new discovery."""
        self._listeners.append(listener)
        entities = self._analyze()
        if entities:
            listener(entities)
            self._schedule_prime_values(entities)

    def _collect_read_topics(self, entities: list[DiscoveredEntity]) -> dict[str, int]:
        """Collect the read topics of discovered entities with their poll priority.

        Sensors disabled by default are left out: they ask for their poll
        priority themselves once a user enables them.  A topic used by several
        entities gets the highest priority (lowest number) among them.
        """
        topics: dict[str, int] = {}

        def _add(topic: str, priority: int) -> None:
            topics[topic] = min(priority, topics.get(topic, priority))

        for entity in entities:
            if isinstance(entity, DiscoveredSensor):
                if entity.enabled_default:
                    _add(entity.topic.read_topic, entity.poll_priority)
                continue
            # Status01 (compressor state) is read by the system controller anyway.
            compressor_state = getattr(entity, "compressor_state", None)
            if compressor_state is not None:
                _add(compressor_state.read_topic, POLL_PRIORITY_SLOW)
            if isinstance(entity, DiscoveredHwcLoading):
                if entity.run_data_status is not None:
                    _add(entity.run_data_status.read_topic, POLL_PRIORITY_LIVE)
                continue
            if isinstance(entity, DiscoveredTimeProgram):
                continue  # read by _read_time_programs(), not polled
            if isinstance(entity, DiscoveredWaterHeater):
                topic_attrs = [
                    entity.mode,
                    entity.target_temperature,
                    entity.current_temperature,
                    entity.sf_mode,
                    entity.holiday_start,
                    entity.holiday_end,
                    entity.holiday_start_time,
                    entity.holiday_end_time,
                    entity.run_data_status,
                ]
            elif isinstance(entity, DiscoveredFlowTempRange):
                topic_attrs = [
                    entity.min_flow_temp,
                    entity.max_flow_temp,
                    entity.current_flow_temp,
                    entity.run_data_status,
                ]
            elif isinstance(entity, DiscoveredCoolTempLimit):
                topic_attrs = [
                    entity.cool_temp,
                    entity.run_data_status,
                ]
            else:  # DiscoveredClimate
                topic_attrs = [
                    entity.mode,
                    entity.current_temperature,
                    entity.target_temperature,
                    entity.target_temperature_high,
                    entity.target_temperature_low,
                    entity.holiday_start,
                    entity.holiday_end,
                    entity.holiday_start_time,
                    entity.holiday_end_time,
                    entity.quick_veto_temp,
                    entity.quick_veto_duration,
                    entity.quick_veto_end_date,
                    entity.quick_veto_end_time,
                    entity.zone_status if entity.has_zone_status else None,
                    entity.effective_target,
                    entity.sf_mode,
                    entity.run_data_status,
                    entity.hc_status,
                    entity.mode_cooling,
                    entity.cooling_start,
                    entity.cooling_end,
                ]
            for cfg in topic_attrs:
                if cfg is not None:
                    _add(cfg.read_topic, POLL_PRIORITY_LIVE)
        return topics

    def _schedule_prime_values(self, entities: list[DiscoveredEntity]) -> None:
        """Give the read topics of *entities* a poll priority, each topic only once.

        Discovery reports the full entity set on every change, so without this
        every change would request all values again.
        """
        if not self._online:
            return
        self._schedule_time_programs(entities)
        self._schedule_priorities(self._collect_read_topics(entities))

    def _schedule_priorities(self, requested: dict[str, int]) -> None:
        topics = {
            topic: priority
            for topic, priority in sorted(requested.items())
            if priority < self._primed_topics.get(topic, priority + 1)
        }
        if not topics:
            return
        self._primed_topics.update(topics)
        self._pending_priorities.update(topics)
        if self._online:
            self._schedule_task(self._prime_values(topics), "ebusd prime values")

    @staticmethod
    def _time_program_topics(program: DiscoveredTimeProgram) -> list[str]:
        topics = [program.timeframes.read_topic]
        for day_slots in program.slots.values():
            topics.extend(cfg.read_topic for cfg in day_slots)
        return topics

    def _schedule_time_programs(
        self, entities: list[DiscoveredEntity], *, refresh: bool = False
    ) -> None:
        programs = [
            e
            for e in entities
            if isinstance(e, DiscoveredTimeProgram)
            and (refresh or e.key not in self._time_programs_read)
        ]
        if programs:
            self._time_programs_read.update((e.key, False) for e in programs)
            self._schedule_task(self._read_time_programs(programs), "ebusd read time programs")

    async def _read_time_programs(self, programs: list[DiscoveredTimeProgram]) -> None:
        """Read every message of *programs* once (plain read, no poll priority)."""
        for program in programs:
            self._time_programs_read[program.key] = await self._read_batch(
                self._time_program_topics(program)
            )

    @callback
    def _refresh_time_programs(self, _now: Any = None) -> None:
        """Re-read all discovered time programs, to notice changes made elsewhere."""
        if self._online:
            self._schedule_time_programs(self._analyze(), refresh=True)

    def prime_topic(self, topic: str, priority: int) -> None:
        """Give one read topic a poll priority, e.g. when a user enables a sensor."""
        if not self._stopping and self._entry.options.get(CONF_PRIME_VALUES, DEFAULT_PRIME_VALUES):
            self._schedule_priorities({topic: priority})

    async def _publish_read(self, topic: str, payload: str = "") -> bool:
        try:
            await mqtt.async_publish(self._hass, f"{topic}/get", payload)
        except HomeAssistantError:
            _LOGGER.debug("Failed to request %s", topic, exc_info=True)
            return False
        return True

    async def _prime_values(self, topics: dict[str, int]) -> None:
        """Publish ?N (the poll priority) to the /get topic of each read topic."""
        for topic, priority in topics.items():
            if self._primed_topics.get(topic) != priority:
                continue
            sent = await self._publish_read(topic, f"?{priority}")
            if self._pending_priorities.get(topic) == priority:
                if sent:
                    del self._pending_priorities[topic]
                else:
                    del self._primed_topics[topic]

    def _handle_uptime(self, payload: bytes | str) -> None:
        """Detect an ebusd restart: it forgets poll priorities and known values.

        After a restart the uptime starts again from zero, so prime every
        discovered entity again and read the candidates of each device once more.
        """
        try:
            uptime = float(json.loads(payload))
        except TypeError, ValueError:
            return
        restarted = self._ebusd_uptime is not None and uptime < self._ebusd_uptime
        self._ebusd_uptime = uptime
        if not restarted:
            return
        _LOGGER.info("ebusd restarted, requesting values again")
        self._reset_daemon()
        if self._online:
            self._cancel_reads()
            self._resume_reads()

    def _reset_daemon(self) -> None:
        """Only a daemon restart invalidates successful reads and poll priorities."""
        self._candidate_sweeps.clear()
        self._primed_topics.clear()
        self._time_programs_read.clear()
        if not self._known_entity_sigs:
            self._discovery_done = False

    @property
    def _online(self) -> bool:
        return self._mqtt_connected and self._running and not self._stopping

    @callback
    def _connection_changed(self, connected: bool, *, daemon: bool = False) -> None:
        was_online = self._online
        if daemon:
            self._running = connected
            if not connected:
                self._reset_daemon()
                self._ebusd_uptime = None
        else:
            self._mqtt_connected = connected
        if was_online == self._online:
            return
        if not self._online:
            self._cancel_reads()
            return
        # Preserve uptime across broker outages to detect a simultaneous daemon restart.
        self._resume_reads()

    def _resume_reads(self) -> None:
        """Retry unfinished work without refreshing completed reads on broker reconnect."""
        for device, complete in self._candidate_sweeps.items():
            if not complete:
                self._schedule_candidates(device)
        for topic in self._pending_priorities:
            self._primed_topics.pop(topic, None)
        self._schedule_priorities(self._pending_priorities)
        self._time_programs_read = {k: v for k, v in self._time_programs_read.items() if v}
        self._schedule_prime_values(self._analyze())
        if not self._discovery_done:
            self._schedule_task(self._discovery_prime(), "ebusd discovery prime")

    def _analyze(self) -> list[DiscoveredEntity]:
        return _analyze(
            self._by_device,
            self._prefix,
            self._display_name,
            max_zones=self._entry.options.get(CONF_MAX_ZONES, DEFAULT_MAX_ZONES),
            zones_with_temp_only=self._entry.options.get(
                CONF_ZONES_WITH_TEMP_ONLY, DEFAULT_ZONES_WITH_TEMP_ONLY
            ),
            cooling_mode=self._entry.options.get(CONF_COOLING, DEFAULT_COOLING),
        )

    @callback
    def _handle_message(self, msg: mqtt.ReceiveMessage) -> None:
        parts = msg.topic.split("/")
        if len(parts) < 3:
            return
        device, msg_name = parts[1], parts[2]
        if msg.topic.endswith(("/get", "/set")):
            return
        if device.lower() == "global":
            if msg_name == "uptime":
                self._handle_uptime(msg.payload)
            elif msg_name == "running" and msg.payload in ("true", "false", b"true", b"false"):
                self._connection_changed(msg.payload in ("true", b"true"), daemon=True)
            return

        # ebusd may use a circuit name we did not anticipate (e.g. "700").
        # Prime that device once as soon as anything appears for it.
        if (
            device not in self._primed_devices
            and device.lower() not in META_DEVICE_NAMES
            and not device.lower().startswith("scan.")
            and self._online
        ):
            self._primed_devices.add(device)
            self._schedule_task(self._prime_device(device), f"ebusd prime {device}")

        # A device ebusd knows about: read every discovery candidate once, so
        # entities whose messages nothing else requests are found after ebusd restarts.
        if (
            device not in self._candidate_sweeps
            and device.lower() not in META_DEVICE_NAMES
            and not device.lower().startswith("scan.")
            and self._online
        ):
            self._schedule_candidates(device)

        try:
            payload = json.loads(msg.payload)
        except json.JSONDecodeError, ValueError:
            payload = msg.payload

        device_msgs = self._by_device.setdefault(device, {})
        if device_msgs.get(msg_name) == payload:
            return  # unchanged  -  skip re-analysis

        device_msgs[msg_name] = payload
        entities = self._analyze()
        new_sigs = frozenset(_entity_sig(e) for e in entities)
        if new_sigs == self._known_entity_sigs:
            return  # no change in entity set or config  -  skip listener calls
        self._known_entity_sigs = new_sigs
        _LOGGER.debug("Discovered entities: %s", sorted(e.name for e in entities))
        for listener in self._listeners:
            listener(entities)
        self._schedule_prime_values(entities)
