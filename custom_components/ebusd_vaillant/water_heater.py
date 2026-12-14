"""Water heater entities for ebusd Vaillant hot water circuits."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components import mqtt
from homeassistant.components.water_heater import (
    WaterHeaterEntity,
    WaterHeaterEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_AWAY_MODE_DURATION,
    DEFAULT_AWAY_MODE_DURATION,
    DOMAIN,
    HWC_OPERATION_MODES,
    MODE_VOCAB_DAY,
    MODE_VOCAB_MANUAL,
    hwc_loading,
)
from .coordinator import EbusdCoordinator
from .device import build_device_info
from .discovery import DiscoveredWaterHeater, TopicConfig, _get, mode_vocab_from_value
from .entity_compat import NativeTemperatureMixin
from .services import register_entity, unregister_entity
from .writes import async_write_setpoint

_LOGGER = logging.getLogger(__name__)

_HOLIDAY_RESET = "01.01.2015"
_DATE_FMT = "%d.%m.%Y"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: EbusdCoordinator = hass.data[DOMAIN][entry.entry_id]
    seen: set[str] = set()
    away_duration = entry.options.get(CONF_AWAY_MODE_DURATION, DEFAULT_AWAY_MODE_DURATION)
    entities_by_key: dict[str, EbusdWaterHeaterEntity] = {}

    def _on_discover(entities: list) -> None:
        new = []
        for e in entities:
            if isinstance(e, DiscoveredWaterHeater):
                if e.name in entities_by_key:
                    hass.async_create_task(entities_by_key[e.name].async_update_config(e))
                elif e.name not in seen:
                    seen.add(e.name)
                    entity = EbusdWaterHeaterEntity(hass, e, coordinator, away_duration)
                    entities_by_key[e.name] = entity
                    new.append(entity)
        if new:
            async_add_entities(new)

    coordinator.add_listener(_on_discover)


class EbusdWaterHeaterEntity(NativeTemperatureMixin, WaterHeaterEntity):
    """Water heater for a hot water circuit: temperature, operation mode, away mode, and on/off."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "ebusd_water_heater"

    def __init__(
        self,
        hass: HomeAssistant,
        config: DiscoveredWaterHeater,
        coordinator: EbusdCoordinator,
        away_duration: int = DEFAULT_AWAY_MODE_DURATION,
    ) -> None:
        self.hass = hass
        self._config = config
        self._coordinator = coordinator
        self._away_duration = away_duration
        self._attr_name = None  # primary entity of the Hot Water device; device name is the label
        self._attr_unique_id = f"ebusd_water_heater_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._attr_min_temp = config.min_temp
        self._attr_max_temp = config.max_temp
        self._attr_target_temperature_step = config.temp_step
        # Learned from HwcOpMode values; discovery's guess until a value reveals it.
        self._mode_vocab = config.mode_vocab
        self._mode_vocab_observed = False
        self._operation_modes = list(config.operation_modes)
        self._update_operation_list()
        self._attr_current_operation: str | None = None
        self._attr_native_current_temperature: float | None = None
        self._attr_native_target_temperature: float | None = None
        self._holiday_start: str | None = None
        self._holiday_end: str | None = None
        self._sf_mode: str | None = None
        self._raw_operation: str | None = None
        self._run_data_statuscode: str | None = None
        self._compressor_state: str | None = None
        self._unsubscribe: list[Any] = []

        features = (
            WaterHeaterEntityFeature.TARGET_TEMPERATURE
            | WaterHeaterEntityFeature.OPERATION_MODE
            | WaterHeaterEntityFeature.ON_OFF
            | WaterHeaterEntityFeature.AWAY_MODE
        )
        self._attr_supported_features = features

    async def async_added_to_hass(self) -> None:
        await self._subscribe(self._config.mode, self._handle_mode)
        await self._subscribe(self._config.target_temperature, self._handle_target_temp)
        if self._config.current_temperature:
            await self._subscribe(self._config.current_temperature, self._handle_current_temp)
        if self._config.holiday_start:
            await self._subscribe(self._config.holiday_start, self._handle_holiday_start)
        if self._config.holiday_end:
            await self._subscribe(self._config.holiday_end, self._handle_holiday_end)
        if self._config.sf_mode:
            await self._subscribe(self._config.sf_mode, self._handle_sf_mode)
        if self._config.run_data_status:
            await self._subscribe(self._config.run_data_status, self._handle_run_data_statuscode)
        if self._config.compressor_state:
            await self._subscribe(self._config.compressor_state, self._handle_compressor_state)
        self._seed_from_coordinator()
        register_entity(self.hass, self)
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        unregister_entity(self.hass, self)
        for unsub in self._unsubscribe:
            unsub()

    async def async_update_config(self, config: DiscoveredWaterHeater) -> None:
        if config.holiday_start and not self._config.holiday_start:
            await self._subscribe(config.holiday_start, self._handle_holiday_start)
            if (v := self._coordinator.get_current_value(config.holiday_start)) is not None:
                self._handle_holiday_start(v)
        if config.holiday_end and not self._config.holiday_end:
            await self._subscribe(config.holiday_end, self._handle_holiday_end)
            if (v := self._coordinator.get_current_value(config.holiday_end)) is not None:
                self._handle_holiday_end(v)
        if config.sf_mode and not self._config.sf_mode:
            await self._subscribe(config.sf_mode, self._handle_sf_mode)
            if (v := self._coordinator.get_current_value(config.sf_mode)) is not None:
                self._handle_sf_mode(v)
        if config.run_data_status and not self._config.run_data_status:
            await self._subscribe(config.run_data_status, self._handle_run_data_statuscode)
            if (v := self._coordinator.get_current_value(config.run_data_status)) is not None:
                self._handle_run_data_statuscode(v)
        if config.compressor_state and not self._config.compressor_state:
            await self._subscribe(config.compressor_state, self._handle_compressor_state)
            if (v := self._coordinator.get_current_value(config.compressor_state)) is not None:
                self._handle_compressor_state(v)
        self._config = config
        if not self._mode_vocab_observed:
            self._set_mode_vocab(config.mode_vocab)
        self._update_operation_list()
        self.async_write_ha_state()

    @callback
    def _update_operation_list(self) -> None:
        self._attr_operation_list = list(self._operation_modes)
        if self._config.sf_mode:
            self._attr_operation_list.append("boost")

    @callback
    def _set_mode_vocab(self, vocab: str) -> None:
        if vocab == self._mode_vocab:
            return
        self._mode_vocab = vocab
        self._operation_modes = list(HWC_OPERATION_MODES[vocab])
        self._update_operation_list()

    def _seed_from_coordinator(self) -> None:
        if (v := self._coordinator.get_current_value(self._config.mode)) is not None:
            self._handle_mode(v)
        if (v := self._coordinator.get_current_value(self._config.target_temperature)) is not None:
            self._handle_target_temp(v)
        if self._config.current_temperature:
            if (
                v := self._coordinator.get_current_value(self._config.current_temperature)
            ) is not None:
                self._handle_current_temp(v)
        if self._config.holiday_start:
            if (v := self._coordinator.get_current_value(self._config.holiday_start)) is not None:
                self._handle_holiday_start(v)
        if self._config.holiday_end:
            if (v := self._coordinator.get_current_value(self._config.holiday_end)) is not None:
                self._handle_holiday_end(v)
        if self._config.sf_mode:
            if (v := self._coordinator.get_current_value(self._config.sf_mode)) is not None:
                self._handle_sf_mode(v)
        for cfg, handler in (
            (self._config.run_data_status, self._handle_run_data_statuscode),
            (self._config.compressor_state, self._handle_compressor_state),
        ):
            if cfg and (v := self._coordinator.get_current_value(cfg)) is not None:
                handler(v)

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
    def _handle_run_data_statuscode(self, value: Any) -> None:
        self._run_data_statuscode = str(value)

    @callback
    def _handle_compressor_state(self, value: Any) -> None:
        self._compressor_state = str(value)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """``heating``: whether the heat pump loads the cylinder right now."""
        if not (self._config.run_data_status or self._config.compressor_state):
            return None
        return {"heating": hwc_loading(self._compressor_state, self._run_data_statuscode)}

    @callback
    def _handle_mode(self, value: str) -> None:
        if (vocab := mode_vocab_from_value(value)) is not None:
            self._mode_vocab_observed = True
            self._set_mode_vocab(vocab)
        self._raw_operation = str(value)
        self._attr_current_operation = "boost" if self._sf_mode == "load" else self._raw_operation

    @callback
    def _handle_target_temp(self, value: Any) -> None:
        try:
            self._attr_native_target_temperature = float(value)
        except (TypeError, ValueError):  # fmt: skip
            pass

    @callback
    def _handle_current_temp(self, value: Any) -> None:
        try:
            self._attr_native_current_temperature = float(value)
        except (TypeError, ValueError):  # fmt: skip
            pass

    @callback
    def _handle_holiday_start(self, value: Any) -> None:
        self._holiday_start = str(value)

    @callback
    def _handle_holiday_end(self, value: Any) -> None:
        self._holiday_end = str(value)

    @callback
    def _handle_sf_mode(self, value: Any) -> None:
        self._sf_mode = str(value)
        if self._raw_operation is not None:
            self._attr_current_operation = (
                "boost" if self._sf_mode == "load" else self._raw_operation
            )

    @property
    def is_away_mode_on(self) -> bool | None:
        if not self._holiday_start or not self._holiday_end:
            return None
        try:
            now = datetime.now().date()
            start = datetime.strptime(self._holiday_start, _DATE_FMT).date()
            end = datetime.strptime(self._holiday_end, _DATE_FMT).date()
            return start <= now <= end
        except ValueError:
            return None

    async def _publish(self, topic: str, payload: str) -> None:
        _LOGGER.debug("MQTT publish: %s -> %s", topic, payload)
        await mqtt.async_publish(self.hass, topic, payload)

    def _warn_no_write(self, what: str) -> None:
        _LOGGER.warning(
            "Cannot set %s for %s: no ebusd write topic. Check that ebusd is not "
            "started with --readonly and that the loaded CSV definitions contain a "
            "writable message (ebusctl find -w).",
            what,
            self.entity_id,
        )

    async def _write_holiday(self, cfg: TopicConfig | None, value: str) -> None:
        if cfg is None or cfg.write_topic is None:
            self._warn_no_write("away mode")
            return
        await self._publish(cfg.write_topic, value)

    async def async_turn_away_mode_on(self) -> None:
        today = datetime.now().date()
        start_str = today.strftime(_DATE_FMT)
        end_str = (today + timedelta(days=self._away_duration)).strftime(_DATE_FMT)
        await self._write_holiday(self._config.holiday_start, start_str)
        await self._write_holiday(self._config.holiday_end, end_str)

    async def async_turn_away_mode_off(self) -> None:
        await self._write_holiday(self._config.holiday_start, _HOLIDAY_RESET)
        await self._write_holiday(self._config.holiday_end, _HOLIDAY_RESET)

    async def async_set_away(self, start_date: date, end_date: date) -> None:
        """Set the holiday period (the ebusd_vaillant.set_away service)."""
        await self._write_holiday(self._config.holiday_start, start_date.strftime(_DATE_FMT))
        await self._write_holiday(self._config.holiday_end, end_date.strftime(_DATE_FMT))

    async def async_cancel_away(self) -> None:
        """Clear the holiday period (the ebusd_vaillant.cancel_away service)."""
        await self.async_turn_away_mode_off()

    async def async_hot_water_boost(self, enable: bool = True) -> None:
        """Load the cylinder once now, or stop it (the ebusd_vaillant.hot_water_boost service)."""
        cfg = self._config.sf_mode
        if cfg is None or cfg.write_topic is None:
            self._warn_no_write("hot water boost")
            return
        await self._publish(cfg.write_topic, "load" if enable else "auto")

    async def async_set_temperature(self, **kwargs: Any) -> None:
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None:
            return
        cfg = self._config.target_temperature
        if cfg.write_topic is None:
            self._warn_no_write("temperature")
            return
        await async_write_setpoint(self, cfg, temp)

    async def async_set_operation_mode(self, operation_mode: str) -> None:
        if operation_mode == "boost":
            if self._config.sf_mode and self._config.sf_mode.write_topic:
                await self._publish(self._config.sf_mode.write_topic, "load")
            else:
                self._warn_no_write("boost")
            return
        if self._config.sf_mode and self._config.sf_mode.write_topic and self._sf_mode == "load":
            await self._publish(self._config.sf_mode.write_topic, "auto")
        if operation_mode in (MODE_VOCAB_DAY, MODE_VOCAB_MANUAL):
            # Either spelling means manual: write the one the controller understands.
            operation_mode = self._mode_vocab
        cfg = self._config.mode
        if cfg.write_topic is None:
            self._warn_no_write("operation mode")
            return
        await self._publish(cfg.write_topic, operation_mode)

    async def async_turn_on(self) -> None:
        await self.async_set_operation_mode("auto")

    async def async_turn_off(self) -> None:
        await self.async_set_operation_mode("off")
