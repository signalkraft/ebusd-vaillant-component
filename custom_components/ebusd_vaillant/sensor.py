"""Sensor entities for ebusd Vaillant."""

from __future__ import annotations

import json
import logging
from typing import Any

from homeassistant.components import mqtt
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import EbusdCoordinator
from .device import build_device_info
from .discovery import SENSOR_KIND_ENUM, SENSOR_KIND_NUMERIC, DiscoveredSensor, _get

_LOGGER = logging.getLogger(__name__)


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
