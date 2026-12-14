"""Sensor entities for ebusd Vaillant."""

from __future__ import annotations

import json
import logging
from typing import Any

from homeassistant.components import mqtt
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later, async_track_point_in_time
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import EbusdCoordinator
from .device import build_device_info, move_time_program_entities
from .discovery import (
    SENSOR_KIND_ENUM,
    SENSOR_KIND_NUMERIC,
    DiscoveredSensor,
    DiscoveredTimeProgram,
    _get,
)
from .time_program import build_schedule, next_change, slot_at
from .time_program_editor import get_editor

_LOGGER = logging.getLogger(__name__)

TIME_PROGRAM_STATES = ["active", "inactive"]
# Wait this long after the last timer message before recomputing the schedule
REFRESH_DELAY_SECONDS = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: EbusdCoordinator = hass.data[DOMAIN][entry.entry_id]
    seen: set[str] = set()

    def _on_discover(entities: list) -> None:
        new: list[SensorEntity] = []
        for e in entities:
            if isinstance(e, DiscoveredTimeProgram):
                if e.key not in seen:
                    seen.add(e.key)
                    new.append(EbusdTimeProgramSensor(hass, coordinator, e))
                else:
                    # device assignment may have changed since the first pass
                    move_time_program_entities(hass, entry, e)
                continue
            if not isinstance(e, DiscoveredSensor) or e.key in seen:
                continue
            if e.kind == SENSOR_KIND_NUMERIC:
                new.append(EbusdSensor(hass, coordinator, e))
            elif e.kind == SENSOR_KIND_ENUM:
                new.append(EbusdEnumSensor(hass, coordinator, e))
            else:
                continue
            seen.add(e.key)
        if new:
            async_add_entities(new)

    coordinator.add_listener(_on_discover)


class _EbusdMqttSensor(SensorEntity):
    """Base class: subscribes to one MQTT topic and hands the field value to _set_value."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, hass: HomeAssistant, coordinator: EbusdCoordinator, config: DiscoveredSensor
    ) -> None:
        self.hass = hass
        self._coordinator = coordinator
        self._config = config
        self._read_topic = config.topic.read_topic
        self._field = config.topic.field
        self._unsubscribe: Any = None
        self._attr_name = config.name
        self._attr_unique_id = f"{config.unique_id_prefix}_{config.key}"
        self._attr_device_class = (
            SensorDeviceClass(config.device_class) if config.device_class else None
        )
        self._attr_state_class = (
            SensorStateClass(config.state_class) if config.state_class else None
        )
        self._attr_native_unit_of_measurement = config.unit
        self._attr_entity_category = (
            EntityCategory(config.entity_category) if config.entity_category else None
        )
        self._attr_entity_registry_enabled_default = config.enabled_default
        if config.translation_key:
            self._attr_translation_key = config.translation_key
        self._attr_device_info = build_device_info(config)

    def _set_value(self, value: Any) -> bool:
        """Store *value* as native value; return False to skip the state write."""
        raise NotImplementedError

    async def async_added_to_hass(self) -> None:
        @callback
        def _handle(msg: mqtt.ReceiveMessage) -> None:
            try:
                payload = json.loads(msg.payload)
            except json.JSONDecodeError, ValueError:
                payload = msg.payload
            value = _get(payload, self._field)
            if value is not None and self._set_value(value):
                self.async_write_ha_state()

        self._unsubscribe = await mqtt.async_subscribe(self.hass, self._read_topic, _handle)
        if not self._config.enabled_default:
            # The coordinator doesn't poll sensors disabled by default; the user enabled this one.
            self._coordinator.prime_topic(self._read_topic, self._config.poll_priority)

    async def async_will_remove_from_hass(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()


class EbusdSensor(_EbusdMqttSensor):
    """Numeric sensor (temperature, pressure, energy, power, COP, counters, ...)."""

    def _set_value(self, value: Any) -> bool:
        try:
            self._attr_native_value = float(value)
        except TypeError, ValueError:
            return False
        return True


class EbusdEnumSensor(_EbusdMqttSensor):
    """Enum sensor for an ebusd value list, e.g. the heat pump status code."""

    def __init__(
        self, hass: HomeAssistant, coordinator: EbusdCoordinator, config: DiscoveredSensor
    ) -> None:
        super().__init__(hass, coordinator, config)
        self._attr_options = list(config.options or ())

    def _set_value(self, value: Any) -> bool:
        state = str(value)
        if state not in self._attr_options:
            # Newer ebusd definitions or devices may know values we don't.
            _LOGGER.debug("%s: adding unknown value %r to options", self.entity_id, state)
            self._attr_options.append(state)
        self._attr_native_value = state
        return True


class EbusdTimeProgramSensor(SensorEntity):
    """Read-only weekly time program (schedule) of a zone, hot water or circulation."""

    # State is "active" while the current time lies inside a time slot.  Attributes:
    # schedule (full week), slot_start / slot_end / slot_temperature, next_change.

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = TIME_PROGRAM_STATES
    _attr_translation_key = "ebusd_time_program"
    # The weekly schedule only changes when it is edited; keep it out of the
    # recorder, which would otherwise store it again on every state change.
    _unrecorded_attributes = frozenset({"schedule"})

    def __init__(
        self, hass: HomeAssistant, coordinator: EbusdCoordinator, config: DiscoveredTimeProgram
    ) -> None:
        self.hass = hass
        self._config = config
        self._editor = get_editor(hass, coordinator, config)
        self._attr_name = config.name
        self._attr_unique_id = f"ebusd_time_program_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._unsub_timer: CALLBACK_TYPE | None = None
        self._unsub_refresh: CALLBACK_TYPE | None = None
        self._attr_native_value: str | None = None
        self._attr_extra_state_attributes: dict[str, Any] = {}

    async def async_added_to_hass(self) -> None:
        await self._editor.async_acquire()
        self.async_on_remove(self._editor.release)
        self.async_on_remove(self._editor.add_bus_listener(self._schedule_refresh))
        if self._editor.bus_received:
            self._refresh()

    @callback
    def _schedule_refresh(self) -> None:
        """Bundle the burst of timer messages (1 + 21 per program) into one update."""
        if self._unsub_refresh is None:
            self._unsub_refresh = async_call_later(
                self.hass, REFRESH_DELAY_SECONDS, self._delayed_refresh
            )

    @callback
    def _delayed_refresh(self, _now: Any) -> None:
        self._unsub_refresh = None
        self._refresh()

    @callback
    def _refresh(self, _now: Any = None) -> None:
        """Recompute state + attributes and schedule the next re-evaluation."""
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None
        if not self._editor.bus_received:
            return
        schedule = build_schedule(
            self._editor.bus_counts, self._editor.bus_payloads, self._config.has_temperature
        )
        now = dt_util.now()
        current = slot_at(schedule, now)
        change = next_change(schedule, now)
        self._attr_native_value = "active" if current else "inactive"
        attrs: dict[str, Any] = {
            "program": self._config.program,
            "schedule": schedule,
            "slot_start": current["start"] if current else None,
            "slot_end": current["end"] if current else None,
            "next_change": change.isoformat() if change else None,
        }
        if self._config.has_temperature:
            attrs["slot_temperature"] = current.get("temperature") if current else None
        self._attr_extra_state_attributes = attrs
        if change is not None:
            self._unsub_timer = async_track_point_in_time(self.hass, self._refresh, change)
        if self.hass is not None and self.entity_id:
            self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        for unsub in (self._unsub_timer, self._unsub_refresh):
            if unsub:
                unsub()
        self._unsub_timer = self._unsub_refresh = None
