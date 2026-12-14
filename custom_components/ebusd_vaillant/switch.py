"""Switch entities for ebusd Vaillant away mode and hot water boost."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import mqtt
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_AWAY_MODE_DURATION,
    CONF_QUICK_VETO_DURATION,
    CONF_QUICK_VETO_TEMP,
    DEFAULT_AWAY_MODE_DURATION,
    DEFAULT_QUICK_VETO_DURATION,
    DEFAULT_QUICK_VETO_TEMP,
    DOMAIN,
    ZONE_SF_MODE_NONE,
    zone_away,
    zone_boost,
    zone_status,
)
from .coordinator import EbusdCoordinator
from .device import build_device_info
from .discovery import DiscoveredClimate, DiscoveredWaterHeater, TopicConfig, _get

_LOGGER = logging.getLogger(__name__)

_HOLIDAY_RESET = "01.01.2015"
_DATE_FMT = "%d.%m.%Y"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: EbusdCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities_by_key: dict[
        str,
        EbusdAwayModeSwitch | EbusdHwcAwayModeSwitch | EbusdHwcBoostSwitch | EbusdQuickVetoSwitch,
    ] = {}
    away_duration = entry.options.get(CONF_AWAY_MODE_DURATION, DEFAULT_AWAY_MODE_DURATION)
    quick_veto_duration = entry.options.get(CONF_QUICK_VETO_DURATION, DEFAULT_QUICK_VETO_DURATION)
    quick_veto_temp = entry.options.get(CONF_QUICK_VETO_TEMP, DEFAULT_QUICK_VETO_TEMP)

    def _on_discover(entities: list) -> None:
        new = []
        for e in entities:
            if isinstance(e, DiscoveredClimate):
                key = f"{e.key}_away_mode"
                if key not in entities_by_key:
                    entity = EbusdAwayModeSwitch(hass, e, away_duration)
                    entities_by_key[key] = entity
                    new.append(entity)
                if e.has_quick_veto:
                    veto_key = f"{e.key}_quick_veto"
                    if veto_key not in entities_by_key:
                        entity = EbusdQuickVetoSwitch(hass, e, quick_veto_temp, quick_veto_duration)
                        entities_by_key[veto_key] = entity
                        new.append(entity)
                    else:
                        veto = entities_by_key[veto_key]
                        if isinstance(veto, EbusdQuickVetoSwitch) and veto.hass is not None:
                            hass.async_create_task(veto.async_update_config(e))
            elif isinstance(e, DiscoveredWaterHeater):
                if e.holiday_start and e.holiday_end:
                    key = f"{e.key}_away_mode"
                    if key not in entities_by_key:
                        entity = EbusdHwcAwayModeSwitch(hass, e, away_duration)
                        entities_by_key[key] = entity
                        new.append(entity)
                if e.sf_mode:
                    key2 = f"{e.key}_boost"
                    if key2 not in entities_by_key:
                        entity = EbusdHwcBoostSwitch(hass, e)
                        entities_by_key[key2] = entity
                        new.append(entity)
        if new:
            async_add_entities(new)

    coordinator.add_listener(_on_discover)


class EbusdAwayModeSwitch(SwitchEntity):
    """Switch to toggle away mode (holiday) for a heating zone, setting start/end dates on ebusd."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_icon = "mdi:airplane-takeoff"

    def __init__(self, hass: HomeAssistant, config: DiscoveredClimate, away_duration: int) -> None:
        self.hass = hass
        self._config = config
        self._away_duration = away_duration
        self._attr_name = "Away Mode"
        self._attr_unique_id = f"ebusd_away_mode_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._holiday_start: str | None = None
        self._holiday_end: str | None = None
        self._zone_status: str | None = None
        self._unsubscribe: list[Any] = []

    async def async_added_to_hass(self) -> None:
        if self._config.zone_status:
            await self._subscribe(self._config.zone_status, self._handle_zone_status)
        if self._config.holiday_start:
            await self._subscribe(self._config.holiday_start, self._handle_holiday_start)
        if self._config.holiday_end:
            await self._subscribe(self._config.holiday_end, self._handle_holiday_end)

    async def async_will_remove_from_hass(self) -> None:
        for unsub in self._unsubscribe:
            unsub()

    async def _subscribe(self, topic_cfg: TopicConfig, handler: Any) -> None:
        @callback
        def _wrap(msg: mqtt.ReceiveMessage) -> None:
            try:
                payload = json.loads(msg.payload)
            except json.JSONDecodeError, ValueError:
                payload = msg.payload
            value = _get(payload, topic_cfg.field)
            if value is not None:
                handler(value)
                self.async_write_ha_state()

        unsub = await mqtt.async_subscribe(self.hass, topic_cfg.read_topic, _wrap)
        self._unsubscribe.append(unsub)

    @callback
    def _handle_holiday_start(self, value: Any) -> None:
        self._holiday_start = str(value)

    @callback
    def _handle_holiday_end(self, value: Any) -> None:
        self._holiday_end = str(value)

    @callback
    def _handle_zone_status(self, value: Any) -> None:
        self._zone_status = zone_status(value)

    @property
    def is_on(self) -> bool:
        if (away := zone_away(self._zone_status)) is not None:
            return away
        if not self._holiday_start or not self._holiday_end:
            return False
        try:
            now = datetime.now().date()
            start = datetime.strptime(self._holiday_start, _DATE_FMT).date()
            end = datetime.strptime(self._holiday_end, _DATE_FMT).date()
            return start <= now <= end
        except ValueError:
            return False

    async def _publish(self, topic: str | None, payload: str) -> None:
        if topic is None:
            _LOGGER.warning(
                "Cannot write %s for %s: no ebusd write topic. Check that ebusd is "
                "not started with --readonly and that the loaded CSV definitions "
                "contain a writable message (ebusctl find -w).",
                self._attr_name,
                self.entity_id or self._attr_name,
            )
            return
        _LOGGER.debug("MQTT publish: %s -> %s", topic, payload)
        await mqtt.async_publish(self.hass, topic, payload)

    async def async_turn_on(self, **kwargs: Any) -> None:
        today = datetime.now().date()
        start_str = today.strftime(_DATE_FMT)
        end_str = (today + timedelta(days=self._away_duration)).strftime(_DATE_FMT)
        await self._publish(self._config.holiday_start.write_topic, start_str)
        await self._publish(self._config.holiday_end.write_topic, end_str)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._publish(self._config.holiday_start.write_topic, _HOLIDAY_RESET)
        await self._publish(self._config.holiday_end.write_topic, _HOLIDAY_RESET)


class EbusdHwcAwayModeSwitch(SwitchEntity):
    """Switch to toggle away mode (holiday) for a hot water circuit, setting dates on ebusd."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_icon = "mdi:airplane-takeoff"

    def __init__(
        self, hass: HomeAssistant, config: DiscoveredWaterHeater, away_duration: int
    ) -> None:
        self.hass = hass
        self._config = config
        self._away_duration = away_duration
        self._attr_name = "Away Mode"
        self._attr_unique_id = f"ebusd_away_mode_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._holiday_start: str | None = None
        self._holiday_end: str | None = None
        self._unsubscribe: list[Any] = []

    async def async_added_to_hass(self) -> None:
        if self._config.holiday_start:
            await self._subscribe(self._config.holiday_start, self._handle_holiday_start)
        if self._config.holiday_end:
            await self._subscribe(self._config.holiday_end, self._handle_holiday_end)

    async def async_will_remove_from_hass(self) -> None:
        for unsub in self._unsubscribe:
            unsub()

    async def _subscribe(self, topic_cfg: TopicConfig, handler: Any) -> None:
        @callback
        def _wrap(msg: mqtt.ReceiveMessage) -> None:
            try:
                payload = json.loads(msg.payload)
            except json.JSONDecodeError, ValueError:
                payload = msg.payload
            value = _get(payload, topic_cfg.field)
            if value is not None:
                handler(value)
                self.async_write_ha_state()

        unsub = await mqtt.async_subscribe(self.hass, topic_cfg.read_topic, _wrap)
        self._unsubscribe.append(unsub)

    @callback
    def _handle_holiday_start(self, value: Any) -> None:
        self._holiday_start = str(value)

    @callback
    def _handle_holiday_end(self, value: Any) -> None:
        self._holiday_end = str(value)

    @property
    def is_on(self) -> bool:
        if not self._holiday_start or not self._holiday_end:
            return False
        try:
            now = datetime.now().date()
            start = datetime.strptime(self._holiday_start, _DATE_FMT).date()
            end = datetime.strptime(self._holiday_end, _DATE_FMT).date()
            return start <= now <= end
        except ValueError:
            return False

    async def _publish(self, topic: str | None, payload: str) -> None:
        if topic is None:
            _LOGGER.warning(
                "Cannot write %s for %s: no ebusd write topic. Check that ebusd is "
                "not started with --readonly and that the loaded CSV definitions "
                "contain a writable message (ebusctl find -w).",
                self._attr_name,
                self.entity_id or self._attr_name,
            )
            return
        _LOGGER.debug("MQTT publish: %s -> %s", topic, payload)
        await mqtt.async_publish(self.hass, topic, payload)

    async def async_turn_on(self, **kwargs: Any) -> None:
        today = datetime.now().date()
        start_str = today.strftime(_DATE_FMT)
        end_str = (today + timedelta(days=self._away_duration)).strftime(_DATE_FMT)
        if self._config.holiday_start:
            await self._publish(self._config.holiday_start.write_topic, start_str)
        if self._config.holiday_end:
            await self._publish(self._config.holiday_end.write_topic, end_str)

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self._config.holiday_start:
            await self._publish(self._config.holiday_start.write_topic, _HOLIDAY_RESET)
        if self._config.holiday_end:
            await self._publish(self._config.holiday_end.write_topic, _HOLIDAY_RESET)


class EbusdHwcBoostSwitch(SwitchEntity):
    """Switch to toggle hot water boost mode (load) on a water heater circuit."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_icon = "mdi:water-boiler-alert"

    def __init__(self, hass: HomeAssistant, config: DiscoveredWaterHeater) -> None:
        self.hass = hass
        self._config = config
        self._attr_name = "Boost"
        self._attr_unique_id = f"ebusd_boost_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._sf_mode: str | None = None
        self._unsubscribe: list[Any] = []

    async def async_added_to_hass(self) -> None:
        if self._config.sf_mode:
            await self._subscribe(self._config.sf_mode, self._handle_sf_mode)

    async def async_will_remove_from_hass(self) -> None:
        for unsub in self._unsubscribe:
            unsub()

    async def _subscribe(self, topic_cfg: TopicConfig, handler: Any) -> None:
        @callback
        def _wrap(msg: mqtt.ReceiveMessage) -> None:
            try:
                payload = json.loads(msg.payload)
            except (json.JSONDecodeError, ValueError):  # fmt: skip
                payload = msg.payload
            value = _get(payload, topic_cfg.field)
            if value is not None:
                handler(value)
                self.async_write_ha_state()

        unsub = await mqtt.async_subscribe(self.hass, topic_cfg.read_topic, _wrap)
        self._unsubscribe.append(unsub)

    @callback
    def _handle_sf_mode(self, value: Any) -> None:
        self._sf_mode = str(value)

    @property
    def is_on(self) -> bool:
        return self._sf_mode == "load"

    async def _publish(self, topic: str | None, payload: str) -> None:
        if topic is None:
            _LOGGER.warning(
                "Cannot write %s for %s: no ebusd write topic. Check that ebusd is "
                "not started with --readonly and that the loaded CSV definitions "
                "contain a writable message (ebusctl find -w).",
                self._attr_name,
                self.entity_id or self._attr_name,
            )
            return
        _LOGGER.debug("MQTT publish: %s -> %s", topic, payload)
        await mqtt.async_publish(self.hass, topic, payload)

    async def async_turn_on(self, **kwargs: Any) -> None:
        if self._config.sf_mode and self._config.sf_mode.write_topic:
            await self._publish(self._config.sf_mode.write_topic, "load")

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self._config.sf_mode and self._config.sf_mode.write_topic:
            await self._publish(self._config.sf_mode.write_topic, "auto")


_DATE_TIME_FMT = "%d.%m.%Y %H:%M:%S"
_QUICK_VETO_CANCEL_DATE = "01.01.2015"
_QUICK_VETO_CANCEL_TIME = "00:00:00"


class EbusdQuickVetoSwitch(SwitchEntity):
    """Switch to activate/cancel quick veto (boost) for a heating zone."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_icon = "mdi:thermometer-chevron-up"

    def __init__(
        self,
        hass: HomeAssistant,
        config: DiscoveredClimate,
        quick_veto_temp: float,
        quick_veto_duration: int,
    ) -> None:
        self.hass = hass
        self._config = config
        self._quick_veto_temp = quick_veto_temp
        self._quick_veto_duration = quick_veto_duration
        self._attr_name = "Quick Veto"
        self._attr_unique_id = f"ebusd_quick_veto_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._quick_veto_end_date: str | None = None
        self._quick_veto_end_time: str | None = None
        self._zone_status: str | None = None
        self._sf_mode: str | None = None
        self._unsubscribe: list[Any] = []

    async def async_added_to_hass(self) -> None:
        if self._config.zone_status:
            await self._subscribe(self._config.zone_status, self._handle_zone_status)
        if self._config.sf_mode:
            await self._subscribe(self._config.sf_mode, self._handle_sf_mode)
        if self._config.quick_veto_end_date:
            await self._subscribe(self._config.quick_veto_end_date, self._handle_end_date)
        if self._config.quick_veto_end_time:
            await self._subscribe(self._config.quick_veto_end_time, self._handle_end_time)

    async def async_will_remove_from_hass(self) -> None:
        for unsub in self._unsubscribe:
            unsub()

    async def _subscribe(self, topic_cfg: TopicConfig, handler: Any) -> None:
        @callback
        def _wrap(msg: mqtt.ReceiveMessage) -> None:
            try:
                payload = json.loads(msg.payload)
            except json.JSONDecodeError, ValueError:
                payload = msg.payload
            value = _get(payload, topic_cfg.field)
            if value is not None:
                handler(value)
                self.async_write_ha_state()

        unsub = await mqtt.async_subscribe(self.hass, topic_cfg.read_topic, _wrap)
        self._unsubscribe.append(unsub)

    @callback
    def _handle_end_date(self, value: Any) -> None:
        self._quick_veto_end_date = str(value)

    @callback
    def _handle_end_time(self, value: Any) -> None:
        self._quick_veto_end_time = str(value)

    @callback
    def _handle_zone_status(self, value: Any) -> None:
        self._zone_status = zone_status(value)

    @callback
    def _handle_sf_mode(self, value: Any) -> None:
        self._sf_mode = str(value).strip().lower()

    async def async_update_config(self, config: DiscoveredClimate) -> None:
        """Pick up Z{n}SFMode when it is discovered after the switch was created."""
        if config.sf_mode and not self._config.sf_mode and self.entity_id:
            await self._subscribe(config.sf_mode, self._handle_sf_mode)
        self._config = config

    @property
    def is_on(self) -> bool:
        if (boost := zone_boost(self._zone_status, self._sf_mode)) is not None:
            return boost
        if not self._quick_veto_end_date or not self._quick_veto_end_time:
            return False
        try:
            veto_end = datetime.strptime(
                f"{self._quick_veto_end_date} {self._quick_veto_end_time}", _DATE_TIME_FMT
            )
            return veto_end > datetime.now()
        except ValueError:
            return False

    async def _publish(self, topic: str | None, payload: str) -> None:
        if topic is None:
            _LOGGER.warning(
                "Cannot write %s for %s: no ebusd write topic. Check that ebusd is "
                "not started with --readonly and that the loaded CSV definitions "
                "contain a writable message (ebusctl find -w).",
                self._attr_name,
                self.entity_id or self._attr_name,
            )
            return
        _LOGGER.debug("MQTT publish: %s -> %s", topic, payload)
        await mqtt.async_publish(self.hass, topic, payload)

    async def async_turn_on(self, **kwargs: Any) -> None:
        qv = self._config.quick_veto_temp
        if qv and qv.write_topic:
            await self._publish(qv.write_topic, str(self._quick_veto_temp))
        qd = self._config.quick_veto_duration
        if qd and qd.write_topic:
            await self._publish(qd.write_topic, str(self._quick_veto_duration))

    async def async_turn_off(self, **kwargs: Any) -> None:
        sf = self._config.sf_mode
        if sf and sf.write_topic:
            # Ends the quick veto right away (see EbusdClimateEntity._cancel_quick_veto).
            await self._publish(sf.write_topic, ZONE_SF_MODE_NONE)
            return
        qd = self._config.quick_veto_duration
        if qd and qd.write_topic:
            await self._publish(qd.write_topic, "0")
        qed = self._config.quick_veto_end_date
        if qed and qed.write_topic:
            await self._publish(qed.write_topic, _QUICK_VETO_CANCEL_DATE)
        qet = self._config.quick_veto_end_time
        if qet and qet.write_topic:
            await self._publish(qet.write_topic, _QUICK_VETO_CANCEL_TIME)
