"""Binary sensor entities for ebusd Vaillant: device faults and hot water cylinder loading."""

from __future__ import annotations

import json
from typing import Any

from homeassistant.components import mqtt
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, hwc_loading
from .coordinator import EbusdCoordinator
from .device import build_device_info
from .discovery import (
    SENSOR_KIND_FAULT,
    DiscoveredHwcLoading,
    DiscoveredSensor,
    TopicConfig,
    _get,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: EbusdCoordinator = hass.data[DOMAIN][entry.entry_id]
    seen: set[str] = set()
    loading_by_key: dict[str, EbusdHwcLoadingSensor] = {}

    def _on_discover(entities: list) -> None:
        new: list[BinarySensorEntity] = []
        for e in entities:
            if isinstance(e, DiscoveredHwcLoading):
                if e.key in loading_by_key:
                    hass.async_create_task(loading_by_key[e.key].async_update_config(e))
                    continue
                loading_by_key[e.key] = EbusdHwcLoadingSensor(hass, coordinator, e)
                new.append(loading_by_key[e.key])
            elif isinstance(e, DiscoveredSensor) and e.kind == SENSOR_KIND_FAULT:
                if e.key not in seen:
                    seen.add(e.key)
                    new.append(EbusdFaultSensor(hass, e))
        if new:
            async_add_entities(new)

    coordinator.add_listener(_on_discover)


def current_errors(payload: Any) -> list[str]:
    """Return the set error codes of an ebusd ``Currenterror`` payload.

    ebusd publishes five slots (``error``, ``error_1``, ...), each ``null`` when
    empty: ``{"error": {"value": null}, "error_1": {"value": null}, ...}``.
    """
    if not isinstance(payload, dict):
        return []
    errors = []
    for slot in payload.values():
        value = slot.get("value") if isinstance(slot, dict) else slot
        if value is not None and value != "":
            errors.append(str(value))
    return errors


class EbusdFaultSensor(BinarySensorEntity):
    """On while the device reports at least one current error."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, hass: HomeAssistant, config: DiscoveredSensor) -> None:
        self.hass = hass
        self._read_topic = config.topic.read_topic
        self._unsubscribe: Any = None
        self._attr_name = config.name
        self._attr_unique_id = f"{config.unique_id_prefix}_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._attr_extra_state_attributes = {"errors": []}

    async def async_added_to_hass(self) -> None:
        @callback
        def _handle(msg: mqtt.ReceiveMessage) -> None:
            try:
                payload = json.loads(msg.payload)
            except json.JSONDecodeError, ValueError:
                return
            errors = current_errors(payload)
            self._attr_is_on = bool(errors)
            self._attr_extra_state_attributes = {"errors": errors}
            self.async_write_ha_state()

        self._unsubscribe = await mqtt.async_subscribe(self.hass, self._read_topic, _handle)

    async def async_will_remove_from_hass(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()


class EbusdHwcLoadingSensor(BinarySensorEntity):
    """On while the heat pump loads the hot water cylinder (compressor or backup heater)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_translation_key = "hwc_loading"

    def __init__(
        self, hass: HomeAssistant, coordinator: EbusdCoordinator, config: DiscoveredHwcLoading
    ) -> None:
        self.hass = hass
        self._coordinator = coordinator
        self._config = config
        self._compressor_state: str | None = None
        self._run_data_statuscode: str | None = None
        self._unsubscribe: list[Any] = []
        self._attr_name = config.name
        self._attr_unique_id = f"ebusd_hwc_loading_{config.key}"
        self._attr_device_info = build_device_info(config)

    async def async_added_to_hass(self) -> None:
        await self._subscribe_new(self._config, None)

    async def async_update_config(self, config: DiscoveredHwcLoading) -> None:
        """Subscribe to a status topic that appeared after the entity was created."""
        await self._subscribe_new(config, self._config)
        self._config = config

    async def _subscribe_new(
        self, config: DiscoveredHwcLoading, old: DiscoveredHwcLoading | None
    ) -> None:
        for cfg, old_cfg, handler in (
            (
                config.compressor_state,
                old.compressor_state if old else None,
                self._handle_compressor_state,
            ),
            (
                config.run_data_status,
                old.run_data_status if old else None,
                self._handle_run_data_statuscode,
            ),
        ):
            if cfg is None or old_cfg is not None:
                continue
            await self._subscribe(cfg, handler)
            if (value := self._coordinator.get_current_value(cfg)) is not None:
                handler(value)
        self._update()

    async def _subscribe(self, topic_cfg: TopicConfig, handler: Any) -> None:
        @callback
        def _handle(msg: mqtt.ReceiveMessage) -> None:
            try:
                payload = json.loads(msg.payload)
            except json.JSONDecodeError, ValueError:
                payload = msg.payload
            value = _get(payload, topic_cfg.field)
            if value is not None:
                handler(value)
                self._update()

        self._unsubscribe.append(
            await mqtt.async_subscribe(self.hass, topic_cfg.read_topic, _handle)
        )

    @callback
    def _handle_compressor_state(self, value: Any) -> None:
        self._compressor_state = str(value)

    @callback
    def _handle_run_data_statuscode(self, value: Any) -> None:
        self._run_data_statuscode = str(value)

    @callback
    def _update(self) -> None:
        self._attr_is_on = hwc_loading(self._compressor_state, self._run_data_statuscode)
        if self.hass and self.entity_id:
            self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        for unsub in self._unsubscribe:
            unsub()
