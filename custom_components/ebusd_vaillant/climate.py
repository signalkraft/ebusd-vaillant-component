"""Climate entities for ebusd Vaillant heating zones."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components import mqtt
from homeassistant.components.climate import (
    PRESET_AWAY,
    PRESET_BOOST,
    PRESET_NONE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    _STAT_HVAC_ACTION_COOLING,
    _STAT_HVAC_ACTION_HEATING,
    CONF_AWAY_MODE_DURATION,
    CONF_QUICK_VETO_DURATION,
    CONF_QUICK_VETO_TEMP,
    DEFAULT_AWAY_MODE_DURATION,
    DEFAULT_QUICK_VETO_DURATION,
    DEFAULT_QUICK_VETO_TEMP,
    DOMAIN,
    EBUSD_TO_HA_HVAC,
    HA_TO_EBUSD_COOLING,
    HA_TO_EBUSD_HVAC,
    ZONE_SF_MODE_NONE,
    ZONE_STATUS_PAUSED,
    heat_pump_activity,
    zone_away,
    zone_boost,
    zone_status,
)
from .coordinator import EbusdCoordinator
from .device import build_device_info
from .discovery import (
    DiscoveredClimate,
    DiscoveredFlowTempRange,
    TopicConfig,
    _get,
    mode_vocab_from_value,
)
from .entity_compat import NativeTemperatureMixin
from .services import register_entity, unregister_entity
from .writes import async_write_setpoint

_LOGGER = logging.getLogger(__name__)

_HA_HVAC_MODE = {
    "auto": HVACMode.AUTO,
    "heat": HVACMode.HEAT,
    "cool": HVACMode.COOL,
    "off": HVACMode.OFF,
}

_HOLIDAY_RESET = "01.01.2015"
_DATE_FMT = "%d.%m.%Y"
_TIME_FMT = "%H:%M:%S"
_QUICK_VETO_CANCEL_DATE = "01.01.2015"
_QUICK_VETO_CANCEL_TIME = "00:00:00"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: EbusdCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities_by_name: dict[str, EbusdClimateEntity] = {}
    flow_temp_by_key: dict[str, EbusdFlowTempRangeEntity] = {}
    away_duration = entry.options.get(CONF_AWAY_MODE_DURATION, DEFAULT_AWAY_MODE_DURATION)
    quick_veto_duration = entry.options.get(CONF_QUICK_VETO_DURATION, DEFAULT_QUICK_VETO_DURATION)
    quick_veto_temp = entry.options.get(CONF_QUICK_VETO_TEMP, DEFAULT_QUICK_VETO_TEMP)

    def _on_discover(entities: list) -> None:
        new = []
        for e in entities:
            if isinstance(e, DiscoveredClimate):
                if e.name in entities_by_name:
                    hass.async_create_task(
                        entities_by_name[e.name].async_update_config(e, coordinator)
                    )
                else:
                    entity = EbusdClimateEntity(
                        hass, e, away_duration, quick_veto_duration, quick_veto_temp
                    )
                    entities_by_name[e.name] = entity
                    new.append(entity)
            elif isinstance(e, DiscoveredFlowTempRange):
                if e.key not in flow_temp_by_key:
                    entity = EbusdFlowTempRangeEntity(hass, e, coordinator)
                    flow_temp_by_key[e.key] = entity
                    new.append(entity)

        if new:
            async_add_entities(new)

    coordinator.add_listener(_on_discover)


class EbusdClimateEntity(NativeTemperatureMixin, ClimateEntity):
    """Climate entity for a heating zone: target temperature, HVAC mode, and boost/away presets."""

    _attr_preset_modes = [PRESET_NONE, PRESET_BOOST, PRESET_AWAY]
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        hass: HomeAssistant,
        config: DiscoveredClimate,
        away_duration: int = DEFAULT_AWAY_MODE_DURATION,
        quick_veto_duration: int = DEFAULT_QUICK_VETO_DURATION,
        quick_veto_temp: float = DEFAULT_QUICK_VETO_TEMP,
    ) -> None:
        self.hass = hass
        self._config = config
        self._away_duration = away_duration
        self._quick_veto_duration = quick_veto_duration
        self._quick_veto_temp = quick_veto_temp
        self._attr_name = None  # primary entity of the Zone device; device name is the label
        self._attr_unique_id = f"ebusd_climate_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._attr_min_temp = config.min_temp
        self._attr_max_temp = config.max_temp
        self._attr_target_temperature_step = config.temp_step

        self._attr_hvac_modes = [_HA_HVAC_MODE[m] for m in config.hvac_modes if m in _HA_HVAC_MODE]
        self._attr_hvac_mode = HVACMode.OFF
        self._attr_hvac_action = HVACAction.OFF

        self._attr_native_current_temperature: float | None = None
        self._attr_native_target_temperature: float | None = None
        self._attr_native_target_temperature_high: float | None = None
        self._attr_native_target_temperature_low: float | None = None

        self._holiday_start: str | None = None
        self._holiday_end: str | None = None
        self._quick_veto_end_date: str | None = None
        self._quick_veto_end_time: str | None = None

        self._heating_mode: str | None = None
        self._cooling_mode: str | None = None
        # Learned from OpMode values; discovery's guess until a value reveals it.
        self._mode_vocab = config.mode_vocab
        self._mode_vocab_observed = False

        self._run_data_statuscode: str | None = None
        self._compressor_state: str | None = None
        self._hc_statuscode: str | None = None
        self._zone_status: str | None = None
        self._sf_mode: str | None = None
        self._effective_target: float | None = None

        features = (
            ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
            | ClimateEntityFeature.PRESET_MODE
        )
        if config.target_temperature:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE
        if config.target_temperature_high or config.target_temperature_low:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
        self._attr_supported_features = features

        self._unsubscribe: dict[Any, Any] = {}

    async def async_added_to_hass(self) -> None:
        register_entity(self.hass, self)
        await self._subscribe(self._config.mode, self._handle_mode)
        if self._config.mode_cooling:
            await self._subscribe(self._config.mode_cooling, self._handle_cooling_mode)
        if self._config.current_temperature:
            await self._subscribe(self._config.current_temperature, self._handle_current_temp)
        if self._config.target_temperature:
            await self._subscribe(self._config.target_temperature, self._handle_target_temp)
        if self._config.target_temperature_high:
            await self._subscribe(self._config.target_temperature_high, self._handle_target_high)
        if self._config.target_temperature_low:
            await self._subscribe(self._config.target_temperature_low, self._handle_target_low)
        if self._config.holiday_start:
            await self._subscribe(self._config.holiday_start, self._handle_holiday_start)
        if self._config.holiday_end:
            await self._subscribe(self._config.holiday_end, self._handle_holiday_end)
        if self._config.quick_veto_end_date:
            await self._subscribe(
                self._config.quick_veto_end_date, self._handle_quick_veto_end_date
            )
        if self._config.quick_veto_end_time:
            await self._subscribe(
                self._config.quick_veto_end_time, self._handle_quick_veto_end_time
            )
        if self._config.run_data_status:
            await self._subscribe(self._config.run_data_status, self._handle_run_data_statuscode)
        if self._config.compressor_state:
            await self._subscribe(self._config.compressor_state, self._handle_compressor_state)
        if self._config.hc_status:
            await self._subscribe(self._config.hc_status, self._handle_hc_statuscode)
        if self._config.zone_status:
            await self._subscribe(self._config.zone_status, self._handle_zone_status)
        if self._config.effective_target:
            await self._subscribe(self._config.effective_target, self._handle_effective_target)
        if self._config.sf_mode:
            await self._subscribe(self._config.sf_mode, self._handle_sf_mode)

    async def async_will_remove_from_hass(self) -> None:
        unregister_entity(self.hass, self)
        for unsub in self._unsubscribe.values():
            unsub()

    async def async_update_config(
        self, config: DiscoveredClimate, coordinator: EbusdCoordinator
    ) -> None:
        """Subscribe to new or changed temperature topics."""
        if (
            config.target_temperature
            and config.target_temperature != self._config.target_temperature
        ):
            await self._subscribe(config.target_temperature, self._handle_target_temp)
            self._attr_supported_features |= ClimateEntityFeature.TARGET_TEMPERATURE
            val = coordinator.get_current_value(config.target_temperature)
            if val is not None:
                self._handle_target_temp(val)
        if (
            config.target_temperature_high
            and config.target_temperature_high != self._config.target_temperature_high
        ):
            await self._subscribe(config.target_temperature_high, self._handle_target_high)
            self._attr_supported_features |= ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
            val = coordinator.get_current_value(config.target_temperature_high)
            if val is not None:
                self._handle_target_high(val)
        if (
            config.target_temperature_low
            and config.target_temperature_low != self._config.target_temperature_low
        ):
            await self._subscribe(config.target_temperature_low, self._handle_target_low)
            self._attr_supported_features |= ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
            val = coordinator.get_current_value(config.target_temperature_low)
            if val is not None:
                self._handle_target_low(val)
        if config.run_data_status and not self._config.run_data_status:
            await self._subscribe(config.run_data_status, self._handle_run_data_statuscode)
            val = coordinator.get_current_value(config.run_data_status)
            if val is not None:
                self._handle_run_data_statuscode(val)
        if config.compressor_state and not self._config.compressor_state:
            await self._subscribe(config.compressor_state, self._handle_compressor_state)
            val = coordinator.get_current_value(config.compressor_state)
            if val is not None:
                self._handle_compressor_state(val)
        if config.hc_status and not self._config.hc_status:
            await self._subscribe(config.hc_status, self._handle_hc_statuscode)
            val = coordinator.get_current_value(config.hc_status)
            if val is not None:
                self._handle_hc_statuscode(val)
        if config.sf_mode and not self._config.sf_mode:
            await self._subscribe(config.sf_mode, self._handle_sf_mode)
            val = coordinator.get_current_value(config.sf_mode)
            if val is not None:
                self._handle_sf_mode(val)
        if config.effective_target and not self._config.effective_target:
            await self._subscribe(config.effective_target, self._handle_effective_target)
            val = coordinator.get_current_value(config.effective_target)
            if val is not None:
                self._handle_effective_target(val)
        if config.mode_cooling and not self._config.mode_cooling:
            await self._subscribe(config.mode_cooling, self._handle_cooling_mode)
            val = coordinator.get_current_value(config.mode_cooling)
            if val is not None:
                self._handle_cooling_mode(val)
        self._attr_hvac_modes = [_HA_HVAC_MODE[m] for m in config.hvac_modes if m in _HA_HVAC_MODE]
        if not self._mode_vocab_observed:
            self._mode_vocab = config.mode_vocab
        self._config = config
        self.async_write_ha_state()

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
        if previous := self._unsubscribe.get(handler):
            previous()
        self._unsubscribe[handler] = unsub

    @callback
    def _determine_hvac_action(self) -> HVACAction:
        """Derive hvac_action from current mode, heat pump state, and per-zone Hc{n}Status."""
        if self._attr_hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        if self._zone_status in ZONE_STATUS_PAUSED:
            return HVACAction.IDLE

        global_heating, global_cooling = heat_pump_activity(
            self._compressor_state, self._run_data_statuscode
        )

        if self._hc_statuscode is not None:
            # Hc{n}Status=1 means this circuit is contributing; 0 means idle for this zone
            zone_active = self._hc_statuscode not in ("0", "false", "inactive", "off")
            if global_heating and zone_active:
                return HVACAction.HEATING
            if global_cooling and zone_active:
                return HVACAction.COOLING
            if global_heating or global_cooling:
                return HVACAction.IDLE
        else:
            if global_heating:
                return HVACAction.HEATING
            if global_cooling:
                return HVACAction.COOLING

        if self._run_data_statuscode is not None or self._compressor_state is not None:
            # The heat pump reports its state, and it neither heats nor cools the zones.
            return HVACAction.IDLE
        # No heat pump state known: guess from the mode.
        if self._attr_hvac_mode == HVACMode.HEAT:
            return HVACAction.HEATING
        if self._attr_hvac_mode == HVACMode.COOL:
            return HVACAction.COOLING
        if self._attr_hvac_mode == HVACMode.AUTO:
            return HVACAction.IDLE
        return HVACAction.OFF

    def _heating_value(self, ha_mode: str) -> str:
        return HA_TO_EBUSD_HVAC[self._mode_vocab][ha_mode]

    def _cooling_value(self, ha_mode: str) -> str:
        return HA_TO_EBUSD_COOLING[self._mode_vocab][ha_mode]

    @callback
    def _learn_mode_vocab(self, value: str) -> None:
        if (vocab := mode_vocab_from_value(value)) is not None:
            self._mode_vocab_observed = True
            self._mode_vocab = vocab

    @callback
    def _handle_mode(self, value: str) -> None:
        self._learn_mode_vocab(value)
        self._heating_mode = str(value)
        self._attr_hvac_mode = self._compute_hvac_mode()
        self._attr_hvac_action = self._determine_hvac_action()

    @callback
    def _handle_cooling_mode(self, value: str) -> None:
        self._learn_mode_vocab(value)
        self._cooling_mode = str(value)
        self._attr_hvac_mode = self._compute_hvac_mode()
        self._attr_hvac_action = self._determine_hvac_action()

    def _compute_hvac_mode(self) -> HVACMode:
        """Combine the heating and cooling op-mode topics into one HVAC mode.

        An active cooling mode (``day``/``manual``) wins over the heating mode;
        otherwise the heating mode decides.  A scheduled cooling mode (``auto``)
        only surfaces as auto when heating is off.
        """
        if self._cooling_mode in ("day", "manual"):
            return HVACMode.COOL
        if self._heating_mode is not None:
            mode = _HA_HVAC_MODE.get(EBUSD_TO_HA_HVAC.get(self._heating_mode, "off"), HVACMode.OFF)
            if mode == HVACMode.OFF and self._cooling_mode == "auto":
                return HVACMode.AUTO
            return mode
        if self._cooling_mode == "auto":
            return HVACMode.AUTO
        return HVACMode.OFF

    @callback
    def _handle_run_data_statuscode(self, value: Any) -> None:
        self._run_data_statuscode = str(value)
        self._attr_hvac_action = self._determine_hvac_action()

    @callback
    def _handle_compressor_state(self, value: Any) -> None:
        self._compressor_state = str(value)
        self._attr_hvac_action = self._determine_hvac_action()

    @callback
    def _handle_hc_statuscode(self, value: Any) -> None:
        self._hc_statuscode = str(value)
        self._attr_hvac_action = self._determine_hvac_action()

    @callback
    def _handle_zone_status(self, value: Any) -> None:
        self._zone_status = zone_status(value)
        self._attr_hvac_action = self._determine_hvac_action()

    @callback
    def _handle_sf_mode(self, value: Any) -> None:
        self._sf_mode = str(value).strip().lower()

    @callback
    def _handle_effective_target(self, value: Any) -> None:
        try:
            target = float(value)
        except TypeError, ValueError:
            return
        self._effective_target = target if target > 0 else None

    def _effective(self) -> float | None:
        """The target the zone works with now, None while it is off or paused."""
        if self._attr_hvac_mode == HVACMode.OFF or self._zone_status in ZONE_STATUS_PAUSED:
            return None
        return self._effective_target

    @property
    def native_target_temperature(self) -> float | None:
        # In auto mode Z{n}DayTemp is not what the zone heats to (the time program
        # or a quick veto decide): show the effective target when there is one.
        if self._config.target_temperature and (effective := self._effective()) is not None:
            return effective
        return self._attr_native_target_temperature

    target_temperature = native_target_temperature

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        attrs: dict[str, Any] = {}
        if self._zone_status is not None:
            attrs["zone_status"] = self._zone_status
        if self._config.effective_target and not self._config.target_temperature:
            # Range mode: the effective target has no place in the range.
            attrs["effective_target_temperature"] = self._effective()
        return attrs or None

    @callback
    def _handle_current_temp(self, value: Any) -> None:
        try:
            self._attr_native_current_temperature = float(value)
        except TypeError, ValueError:
            pass

    @callback
    def _handle_target_temp(self, value: Any) -> None:
        try:
            self._attr_native_target_temperature = float(value)
        except TypeError, ValueError:
            pass

    @callback
    def _handle_target_high(self, value: Any) -> None:
        try:
            self._attr_native_target_temperature_high = float(value)
        except TypeError, ValueError:
            pass

    @callback
    def _handle_target_low(self, value: Any) -> None:
        try:
            self._attr_native_target_temperature_low = float(value)
        except TypeError, ValueError:
            pass

    @callback
    def _handle_holiday_start(self, value: Any) -> None:
        self._holiday_start = str(value)

    @callback
    def _handle_holiday_end(self, value: Any) -> None:
        self._holiday_end = str(value)

    @callback
    def _handle_quick_veto_end_date(self, value: Any) -> None:
        self._quick_veto_end_date = str(value)

    @callback
    def _handle_quick_veto_end_time(self, value: Any) -> None:
        self._quick_veto_end_time = str(value)

    @property
    def preset_mode(self) -> str | None:
        if not (self._attr_supported_features & ClimateEntityFeature.PRESET_MODE):
            return None
        boost = zone_boost(self._zone_status, self._sf_mode)
        if boost:
            return PRESET_BOOST
        away = zone_away(self._zone_status)
        if away is not None:
            return PRESET_AWAY if away else PRESET_NONE
        if boost is None and self._quick_veto_end_date and self._quick_veto_end_time:
            try:
                veto_end = datetime.strptime(
                    f"{self._quick_veto_end_date} {self._quick_veto_end_time}",
                    f"{_DATE_FMT} {_TIME_FMT}",
                )
                if veto_end > datetime.now():
                    return PRESET_BOOST
            except ValueError:
                pass
        if self._holiday_start and self._holiday_end:
            try:
                now = datetime.now().date()
                start = datetime.strptime(self._holiday_start, _DATE_FMT).date()
                end = datetime.strptime(self._holiday_end, _DATE_FMT).date()
                if start <= now <= end:
                    return PRESET_AWAY
            except ValueError:
                pass
        return PRESET_NONE

    async def _publish(self, topic: str, payload: str) -> None:
        _LOGGER.debug("MQTT publish: %s -> %s", topic, payload)
        await mqtt.async_publish(self.hass, topic, payload)

    def _warn_no_write(self, what: str, cfg: TopicConfig | None) -> None:
        """Log a diagnosable warning when a required write topic is unavailable."""
        _LOGGER.warning(
            "Cannot set %s for %s: no ebusd write topic. Check that ebusd is not "
            "started with --readonly and that the loaded CSV definitions contain a "
            "writable message for this value (ebusctl find -w).",
            what,
            self.entity_id or self._config.name,
        )

    async def _write_mode(self, cfg: TopicConfig | None, value: str) -> None:
        if cfg is None or cfg.write_topic is None:
            self._warn_no_write("HVAC mode", cfg)
            return
        payload = json.dumps({cfg.write_key: value}) if cfg.write_key else value
        await self._publish(cfg.write_topic, payload)

    async def _cancel_quick_veto(self) -> None:
        sf = self._config.sf_mode
        if sf and sf.write_topic:
            # Ends the quick veto right away; the controller ignores a zero duration
            # and a past end date for 30 minutes.
            await self._publish(sf.write_topic, ZONE_SF_MODE_NONE)
            return
        if self._config.quick_veto_duration and self._config.quick_veto_duration.write_topic:
            await self._publish(self._config.quick_veto_duration.write_topic, "0")
        if self._config.quick_veto_end_date and self._config.quick_veto_end_date.write_topic:
            await self._publish(
                self._config.quick_veto_end_date.write_topic, _QUICK_VETO_CANCEL_DATE
            )
        if self._config.quick_veto_end_time and self._config.quick_veto_end_time.write_topic:
            await self._publish(
                self._config.quick_veto_end_time.write_topic, _QUICK_VETO_CANCEL_TIME
            )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        current = self.preset_mode
        if current == PRESET_BOOST and preset_mode != PRESET_BOOST:
            await self._cancel_quick_veto()
            await self._read_back_zone()
        if preset_mode == PRESET_BOOST and current != PRESET_BOOST:
            # Boost = start a quick veto at the configured quick-veto temperature for
            # the configured duration, the same write path as the Quick Veto switch.
            await self._publish_quick_veto(self._quick_veto_temp)
        if preset_mode == PRESET_AWAY and current != PRESET_AWAY:
            today = datetime.now().date()
            start_str = today.strftime(_DATE_FMT)
            end_str = (today + timedelta(days=self._away_duration)).strftime(_DATE_FMT)
            await self._write_holiday(self._config.holiday_start, start_str)
            await self._write_holiday(self._config.holiday_end, end_str)
        elif preset_mode != PRESET_AWAY and current == PRESET_AWAY:
            await self._write_holiday(self._config.holiday_start, _HOLIDAY_RESET)
            await self._write_holiday(self._config.holiday_end, _HOLIDAY_RESET)

    async def _write_holiday(self, cfg: TopicConfig | None, value: str) -> None:
        if cfg is None or cfg.write_topic is None:
            self._warn_no_write("holiday date", cfg)
            return
        await self._publish(cfg.write_topic, value)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.COOL:
            if self._config.mode_cooling is None:
                self._warn_no_write("cooling mode", self._config.mode_cooling)
                return
            # Wake the heating circuit if it is off so cooling can run, then
            # select manual cooling (day) on the separate cooling op-mode topic.
            if self._heating_mode == "off":
                await self._write_mode(self._config.mode, "auto")
            await self._write_mode(self._config.mode_cooling, self._cooling_value("cool"))
            return
        if hvac_mode == HVACMode.HEAT:
            await self._write_mode(self._config.mode, self._heating_value("heat"))
            return
        if hvac_mode == HVACMode.AUTO:
            await self._write_mode(self._config.mode, self._heating_value("auto"))
            if self._config.mode_cooling is not None:
                await self._write_mode(self._config.mode_cooling, self._cooling_value("auto"))
            return
        if hvac_mode == HVACMode.OFF:
            await self._write_mode(self._config.mode, self._heating_value("off"))
            if self._config.mode_cooling is not None:
                await self._write_mode(self._config.mode_cooling, self._cooling_value("off"))
            return
        self._warn_no_write(f"HVAC mode {hvac_mode}", self._config.mode)

    async def _write_cooling_date(self, cfg: TopicConfig | None, value: date) -> None:
        if cfg is None or cfg.write_topic is None:
            self._warn_no_write("cooling date", cfg)
            return
        if cfg.write_fields:
            values = {"day": value.day, "month": value.month, "year": value.year % 100}
            payload = json.dumps({name: values.get(name.lower(), 0) for name in cfg.write_fields})
        else:
            # ebusd's CSV date messages use "day;month;year" (two-digit year).
            payload = f"{value.day};{value.month};{value.year % 100}"
        await self._publish(cfg.write_topic, payload)

    async def _write_cooling_dates(self, start: date, end: date) -> None:
        await self._write_cooling_date(self._config.cooling_start, start)
        await self._write_cooling_date(self._config.cooling_end, end)

    async def async_set_cooling_for_days(self, duration_days: int) -> None:
        """Start manual cooling for *duration_days* (the ebusd_vaillant service)."""
        today = date.today()
        await self._write_cooling_dates(today, today + timedelta(days=duration_days))
        if self._config.mode_cooling is not None:
            await self._write_mode(self._config.mode_cooling, self._cooling_value("cool"))

    async def async_cancel_cooling_for_days(self) -> None:
        """Cancel the cooling season window by writing past dates."""
        past = date(2019, 1, 1)
        await self._write_cooling_dates(past, past)
        if self._config.mode_cooling is not None:
            await self._write_mode(self._config.mode_cooling, self._cooling_value("off"))

    async def async_set_quick_veto(
        self, temperature: float, duration_hours: float | None = None
    ) -> None:
        """Start a quick veto (the ebusd_vaillant.set_quick_veto service)."""
        await self._publish_quick_veto(temperature, duration_hours)

    async def async_cancel_quick_veto(self) -> None:
        """End a running quick veto (the ebusd_vaillant.cancel_quick_veto service)."""
        await self._cancel_quick_veto()
        await self._read_back_zone()

    async def async_set_away(self, start_date: date, end_date: date) -> None:
        """Set the holiday period (the ebusd_vaillant.set_away service)."""
        await self._write_holiday(self._config.holiday_start, start_date.strftime(_DATE_FMT))
        await self._write_holiday(self._config.holiday_end, end_date.strftime(_DATE_FMT))

    async def async_cancel_away(self) -> None:
        """Clear the holiday period (the ebusd_vaillant.cancel_away service)."""
        await self._write_holiday(self._config.holiday_start, _HOLIDAY_RESET)
        await self._write_holiday(self._config.holiday_end, _HOLIDAY_RESET)

    async def _publish_quick_veto(self, temp: float, duration: float | None = None) -> None:
        qv = self._config.quick_veto_temp
        if qv and qv.write_topic:
            # Writing the quick veto temperature starts it, even when it is unchanged.
            await async_write_setpoint(self, qv, temp, skip_unchanged=False)
        else:
            self._warn_no_write("quick veto temperature", qv)
        qd = self._config.quick_veto_duration
        if qd and qd.write_topic:
            hours = self._quick_veto_duration if duration is None else duration
            await self._publish(qd.write_topic, f"{hours:g}")
        else:
            self._warn_no_write("quick veto duration", qd)
        await self._read_back_zone()

    async def _read_back_zone(self) -> None:
        """Read the zone state once after a change, instead of waiting for the next poll."""
        cfgs = [
            self._config.zone_status if self._config.has_zone_status else None,
            self._config.sf_mode,
            self._config.effective_target,
            self._config.quick_veto_end_date,
            self._config.quick_veto_end_time,
        ]
        for cfg in cfgs:
            if cfg is not None:
                await self._publish(f"{cfg.read_topic}/get", "")

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if ATTR_TEMPERATURE in kwargs and self._config.target_temperature:
            await self._publish_quick_veto(kwargs[ATTR_TEMPERATURE])

        high = kwargs.get("target_temp_high")
        low = kwargs.get("target_temp_low")
        if high is not None and self._config.target_temperature_high:
            cfg = self._config.target_temperature_high
            if cfg.write_topic:
                await async_write_setpoint(self, cfg, high)
            else:
                self._warn_no_write("target temperature", cfg)
        if low is not None and self._config.target_temperature_low:
            await self._publish_quick_veto(low)

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.AUTO)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)


class _EbusdSetpointBase(NativeTemperatureMixin, ClimateEntity):
    """Shared base for simple setpoint-only climate entities (no modes or presets)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_hvac_action = HVACAction.IDLE

    def __init__(self, hass: HomeAssistant, coordinator: EbusdCoordinator) -> None:
        self.hass = hass
        self._coordinator = coordinator
        self._run_data_statuscode: str | None = None
        self._unsubscribe: list[Any] = []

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

    def _seed(self, topic_cfg: TopicConfig, handler: Any) -> None:
        if (v := self._coordinator.get_current_value(topic_cfg)) is not None:
            handler(v)

    async def _subscribe_run_data_status(self, topic_cfg: TopicConfig | None) -> None:
        if topic_cfg is None:
            return
        await self._subscribe(topic_cfg, self._handle_run_data_statuscode)
        self._seed(topic_cfg, self._handle_run_data_statuscode)

    @callback
    def _handle_run_data_statuscode(self, value: Any) -> None:
        self._run_data_statuscode = str(value)
        self._attr_hvac_action = self._compute_hvac_action()

    def _compute_hvac_action(self) -> HVACAction:
        if self._run_data_statuscode in _STAT_HVAC_ACTION_HEATING:
            return HVACAction.HEATING
        if self._run_data_statuscode in _STAT_HVAC_ACTION_COOLING:
            return HVACAction.COOLING
        return HVACAction.IDLE

    async def async_will_remove_from_hass(self) -> None:
        for unsub in self._unsubscribe:
            unsub()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        pass


class EbusdFlowTempRangeEntity(_EbusdSetpointBase):
    """Min/max heating circuit flow temperature range (Hc{n}MinFlowTempDesired / Max)."""

    _attr_hvac_modes = [HVACMode.AUTO]
    _attr_hvac_mode = HVACMode.AUTO
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE_RANGE

    def __init__(
        self, hass: HomeAssistant, config: DiscoveredFlowTempRange, coordinator: EbusdCoordinator
    ) -> None:
        super().__init__(hass, coordinator)
        self._config = config
        self._attr_name = "Heating Flow Temperature"
        self._attr_unique_id = f"ebusd_flow_temp_range_{config.key}"
        self._attr_device_info = build_device_info(config)
        self._attr_min_temp = config.min_temp
        self._attr_max_temp = config.max_temp
        self._attr_target_temperature_step = config.temp_step
        self._attr_native_target_temperature_low: float | None = None
        self._attr_native_target_temperature_high: float | None = None
        self._attr_native_current_temperature: float | None = None

    async def async_added_to_hass(self) -> None:
        await self._subscribe(self._config.min_flow_temp, self._handle_min)
        await self._subscribe(self._config.max_flow_temp, self._handle_max)
        if self._config.current_flow_temp:
            await self._subscribe(self._config.current_flow_temp, self._handle_current_flow_temp)
            self._seed(self._config.current_flow_temp, self._handle_current_flow_temp)
        await self._subscribe_run_data_status(self._config.run_data_status)
        self._seed(self._config.min_flow_temp, self._handle_min)
        self._seed(self._config.max_flow_temp, self._handle_max)
        self.async_write_ha_state()

    @callback
    def _handle_min(self, value: Any) -> None:
        try:
            self._attr_native_target_temperature_low = float(value)
        except TypeError, ValueError:
            pass

    @callback
    def _handle_max(self, value: Any) -> None:
        try:
            self._attr_native_target_temperature_high = float(value)
        except TypeError, ValueError:
            pass

    @callback
    def _handle_current_flow_temp(self, value: Any) -> None:
        try:
            self._attr_native_current_temperature = float(value)
        except TypeError, ValueError:
            pass

    async def async_set_temperature(self, **kwargs: Any) -> None:
        low = kwargs.get("target_temp_low")
        high = kwargs.get("target_temp_high")
        if low is not None and self._config.min_flow_temp.write_topic:
            await async_write_setpoint(self, self._config.min_flow_temp, low)
        if high is not None and self._config.max_flow_temp.write_topic:
            await async_write_setpoint(self, self._config.max_flow_temp, high)
