"""Datetime entities for ebusd Vaillant."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Any

from homeassistant.components import mqtt
from homeassistant.components.datetime import DateTimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN, zone_boost, zone_status
from .coordinator import EbusdCoordinator
from .device import build_device_info
from .discovery import DiscoveredClimate, DiscoveredWaterHeater, TopicConfig, _get

_LOGGER = logging.getLogger(__name__)

_DATE_FMT = "%d.%m.%Y"
_TIME_FMT = "%H:%M:%S"
_HOLIDAY_RESET = "01.01.2015"


def _local(value: datetime) -> datetime:
    """Controller dates and times are local time: attach Home Assistant's time zone."""
    return value.replace(tzinfo=dt_util.get_default_time_zone())


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: EbusdCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities_by_key: dict[str, DateTimeEntity] = {}

    def _on_discover(entities: list) -> None:
        new = []
        for e in entities:
            if isinstance(e, DiscoveredClimate):
                key = f"{e.key}_quick_veto_end"
                if key in entities_by_key:
                    hass.async_create_task(entities_by_key[key].async_update_config(e))
                else:
                    entity = EbusdQuickVetoEndEntity(hass, e)
                    entities_by_key[key] = entity
                    new.append(entity)
                key = f"{e.key}_holiday_start"
                if key in entities_by_key:
                    hass.async_create_task(entities_by_key[key].async_update_config(e))
                else:
                    entity = EbusdHolidayEntity(
                        hass,
                        coordinator,
                        e,
                        "holiday_start",
                        "holiday_start_time",
                        "Holiday Start",
                        "holiday_start",
                    )
                    entities_by_key[key] = entity
                    new.append(entity)
                key = f"{e.key}_holiday_end"
                if key in entities_by_key:
                    hass.async_create_task(entities_by_key[key].async_update_config(e))
                else:
                    entity = EbusdHolidayEntity(
                        hass,
                        coordinator,
                        e,
                        "holiday_end",
                        "holiday_end_time",
                        "Holiday End",
                        "holiday_end",
                    )
                    entities_by_key[key] = entity
                    new.append(entity)
                for date_attr, name, suffix in (
                    ("cooling_start", "Cooling Season Start", "cooling_start"),
                    ("cooling_end", "Cooling Season End", "cooling_end"),
                ):
                    if getattr(e, date_attr) is None:
                        continue
                    key = f"{e.key}_{suffix}"
                    if key in entities_by_key:
                        hass.async_create_task(entities_by_key[key].async_update_config(e))
                    else:
                        entity = EbusdCoolingDateEntity(
                            hass,
                            coordinator,
                            e,
                            date_attr,
                            name,
                            suffix,
                        )
                        entities_by_key[key] = entity
                        new.append(entity)
            elif isinstance(e, DiscoveredWaterHeater):
                if e.holiday_start:
                    key = f"{e.key}_hwc_holiday_start"
                    if key not in entities_by_key:
                        entity = EbusdHolidayEntity(
                            hass,
                            coordinator,
                            e,
                            "holiday_start",
                            "holiday_start_time",
                            "Holiday Start",
                            "hwc_holiday_start",
                        )
                        entities_by_key[key] = entity
                        new.append(entity)
                if e.holiday_end:
                    key = f"{e.key}_hwc_holiday_end"
                    if key not in entities_by_key:
                        entity = EbusdHolidayEntity(
                            hass,
                            coordinator,
                            e,
                            "holiday_end",
                            "holiday_end_time",
                            "Holiday End",
                            "hwc_holiday_end",
                        )
                        entities_by_key[key] = entity
                        new.append(entity)
        if new:
            async_add_entities(new)

    coordinator.add_listener(_on_discover)


class EbusdQuickVetoEndEntity(DateTimeEntity):
    """Datetime entity showing when the quick veto expires on a heating zone."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, hass: HomeAssistant, config: DiscoveredClimate) -> None:
        self.hass = hass
        self._config = config
        self._attr_name = "Quick Veto End"
        self._attr_unique_id = f"ebusd_quick_veto_end_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._attr_native_value: datetime | None = None
        self._end_date: str | None = None
        self._end_time: str | None = None
        self._zone_status: str | None = None
        self._sf_mode: str | None = None
        self._unsubscribe: list[Any] = []

    async def async_added_to_hass(self) -> None:
        # The end stays at its old value when a quick veto ends early.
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
                self._update_native_value()
                self.async_write_ha_state()

        unsub = await mqtt.async_subscribe(self.hass, topic_cfg.read_topic, _wrap)
        self._unsubscribe.append(unsub)

    @callback
    def _handle_end_date(self, value: Any) -> None:
        self._end_date = str(value)

    @callback
    def _handle_end_time(self, value: Any) -> None:
        self._end_time = str(value)

    @callback
    def _handle_zone_status(self, value: Any) -> None:
        self._zone_status = zone_status(value)

    @callback
    def _handle_sf_mode(self, value: Any) -> None:
        self._sf_mode = str(value).strip().lower()

    async def async_update_config(self, config: DiscoveredClimate) -> None:
        """Pick up Z{n}SFMode when it is discovered after the entity was created."""
        if config.sf_mode and not self._config.sf_mode and self.entity_id:
            await self._subscribe(config.sf_mode, self._handle_sf_mode)
        self._config = config

    def _update_native_value(self) -> None:
        if not self._end_date or not self._end_time:
            self._attr_native_value = None
            return
        if zone_boost(self._zone_status, self._sf_mode) is False:
            self._attr_native_value = None
            return
        try:
            dt = _local(
                datetime.strptime(f"{self._end_date} {self._end_time}", f"{_DATE_FMT} {_TIME_FMT}")
            )
            self._attr_native_value = None if dt < dt_util.now() else dt
        except ValueError:
            self._attr_native_value = None

    async def async_set_value(self, value: datetime) -> None:
        pass


class EbusdHolidayEntity(DateTimeEntity):
    """Datetime entity for holiday start/end dates on a heating zone or hot water circuit."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _config: DiscoveredClimate | DiscoveredWaterHeater

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: EbusdCoordinator,
        config: DiscoveredClimate | DiscoveredWaterHeater,
        date_attr: str,
        time_attr: str,
        name_suffix: str,
        unique_id_suffix: str,
    ) -> None:
        self.hass = hass
        self._coordinator = coordinator
        self._config = config
        self._date_attr = date_attr
        self._time_attr = time_attr
        self._attr_name = name_suffix
        self._attr_unique_id = f"ebusd_{unique_id_suffix}_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._attr_native_value: datetime | None = None
        self._date: str | None = None
        self._time: str | None = None
        time_cfg = getattr(config, time_attr)
        if not time_cfg:
            self._time = "00:00:00"
        self._unsubscribe: list[Any] = []

    async def async_added_to_hass(self) -> None:
        date_cfg = getattr(self._config, self._date_attr)
        if date_cfg:
            await self._subscribe(date_cfg, self._handle_date)
        time_cfg = getattr(self._config, self._time_attr)
        if time_cfg:
            await self._subscribe(time_cfg, self._handle_time)

    async def async_update_config(self, config: DiscoveredClimate | DiscoveredWaterHeater) -> None:
        old_time_cfg = getattr(self._config, self._time_attr)
        new_time_cfg = getattr(config, self._time_attr)
        if new_time_cfg and not old_time_cfg:
            await self._subscribe(new_time_cfg, self._handle_time)
            val = self._coordinator.get_current_value(new_time_cfg)
            if val is not None:
                self._time = str(val)
            else:
                self._time = "00:00:00"
            self._update_native_value()
            self.async_write_ha_state()
        self._config = config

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
                self._update_native_value()
                self.async_write_ha_state()

        unsub = await mqtt.async_subscribe(self.hass, topic_cfg.read_topic, _wrap)
        self._unsubscribe.append(unsub)

    @callback
    def _handle_date(self, value: Any) -> None:
        self._date = str(value)

    @callback
    def _handle_time(self, value: Any) -> None:
        self._time = str(value)

    def _update_native_value(self) -> None:
        if not self._date or not self._time or self._date == _HOLIDAY_RESET:
            self._attr_native_value = None
            return
        try:
            self._attr_native_value = _local(
                datetime.strptime(f"{self._date} {self._time}", f"{_DATE_FMT} {_TIME_FMT}")
            )
        except ValueError:
            self._attr_native_value = None

    async def async_set_value(self, value: datetime) -> None:
        # Home Assistant passes UTC; the controller wants its local date.
        date_str = dt_util.as_local(value).strftime(_DATE_FMT)
        date_cfg = getattr(self._config, self._date_attr)
        if date_cfg is None or date_cfg.write_topic is None:
            _LOGGER.warning(
                "Cannot set %s for %s: no ebusd write topic. Check that ebusd is not "
                "started with --readonly and that the loaded CSV definitions contain a "
                "writable message (ebusctl find -w).",
                self._attr_name,
                self.entity_id,
            )
            return
        _LOGGER.debug("MQTT publish: %s -> %s", date_cfg.write_topic, date_str)
        await mqtt.async_publish(self.hass, date_cfg.write_topic, date_str)


class EbusdCoolingDateEntity(DateTimeEntity):
    """Cooling season start/end date (CoolingStartDate / CoolingEndDate)."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: EbusdCoordinator,
        config: DiscoveredClimate,
        date_attr: str,
        name_suffix: str,
        unique_id_suffix: str,
    ) -> None:
        self.hass = hass
        self._coordinator = coordinator
        self._config = config
        self._date_attr = date_attr
        self._attr_name = name_suffix
        self._attr_unique_id = f"ebusd_{unique_id_suffix}_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._attr_native_value: datetime | None = None
        self._unsubscribe: list[Any] = []

    async def async_added_to_hass(self) -> None:
        cfg = getattr(self._config, self._date_attr)
        if cfg:
            await self._subscribe(cfg)
            value = self._coordinator.get_current_value(cfg)
            if value is not None:
                self._handle_value(value)

    async def async_update_config(self, config: DiscoveredClimate) -> None:
        old_cfg = getattr(self._config, self._date_attr)
        new_cfg = getattr(config, self._date_attr)
        if new_cfg and not old_cfg:
            await self._subscribe(new_cfg)
            value = self._coordinator.get_current_value(new_cfg)
            if value is not None:
                self._handle_value(value)
        self._config = config
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        for unsub in self._unsubscribe:
            unsub()

    async def _subscribe(self, topic_cfg: TopicConfig) -> None:
        @callback
        def _wrap(msg: mqtt.ReceiveMessage) -> None:
            try:
                payload = json.loads(msg.payload)
            except json.JSONDecodeError, ValueError:
                payload = msg.payload
            self._handle_value(_get(payload, topic_cfg.field))
            self.async_write_ha_state()

        unsub = await mqtt.async_subscribe(self.hass, topic_cfg.read_topic, _wrap)
        self._unsubscribe.append(unsub)

    def _handle_value(self, value: Any) -> None:
        parsed = self._parse_date(value)
        self._attr_native_value = (
            _local(datetime.combine(parsed, datetime.min.time())) if parsed else None
        )

    @staticmethod
    def _parse_date(value: Any) -> date | None:
        if isinstance(value, dict):

            def _unwrap(item: Any) -> Any:
                return item.get("value") if isinstance(item, dict) else item

            fields = {k.lower(): _unwrap(v) for k, v in value.items()}
            try:
                return date(
                    int(fields["year"]) + (2000 if int(fields["year"]) < 100 else 0),
                    int(fields["month"]),
                    int(fields["day"]),
                )
            except KeyError, TypeError, ValueError:
                return None
        if isinstance(value, str):
            text = value.strip()
            for fmt in (_DATE_FMT, "%d.%m.%y"):
                try:
                    return datetime.strptime(text, fmt).date()
                except ValueError:
                    pass
            parts = text.split(";")
            if len(parts) == 3:
                try:
                    year = int(parts[2])
                    return date(year + (2000 if year < 100 else 0), int(parts[1]), int(parts[0]))
                except ValueError:
                    pass
        return None

    async def async_set_value(self, value: datetime) -> None:
        cfg = getattr(self._config, self._date_attr)
        if cfg is None or cfg.write_topic is None:
            _LOGGER.warning(
                "Cannot set %s for %s: no ebusd write topic. Check ebusd --readonly "
                "and the loaded CSV definitions.",
                self._attr_name,
                self.entity_id,
            )
            return
        day = dt_util.as_local(value).date()
        if cfg.write_fields:
            values = {"day": day.day, "month": day.month, "year": day.year % 100}
            payload = json.dumps({name: values.get(name.lower(), 0) for name in cfg.write_fields})
        else:
            payload = f"{day.day};{day.month};{day.year % 100}"
        _LOGGER.debug("MQTT publish: %s -> %s", cfg.write_topic, payload)
        await mqtt.async_publish(self.hass, cfg.write_topic, payload)
