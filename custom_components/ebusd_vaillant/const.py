DOMAIN = "ebusd_vaillant"

DEFAULT_MANUFACTURER = "Vaillant"
DEFAULT_AREA = "Heating"

CONF_MQTT_PREFIX = "mqtt_prefix"
DEFAULT_MQTT_PREFIX = "ebusd"

CONF_NAME = "name"
DEFAULT_NAME = "Vaillant"

CONF_AWAY_MODE_DURATION = "away_mode_duration"
DEFAULT_AWAY_MODE_DURATION = 7

CONF_QUICK_VETO_DURATION = "quick_veto_duration"
DEFAULT_QUICK_VETO_DURATION = 3

CONF_QUICK_VETO_TEMP = "quick_veto_temp"
DEFAULT_QUICK_VETO_TEMP = 21.0

CONF_MAX_ZONES = "max_zones"
DEFAULT_MAX_ZONES = 4

CONF_ZONES_WITH_TEMP_ONLY = "zones_with_temp_only"
DEFAULT_ZONES_WITH_TEMP_ONLY = True

CONF_PRIME_VALUES = "prime_poll_values"
DEFAULT_PRIME_VALUES = True

# Operating mode vocabulary of the controller definitions (Z{n}OpMode, HwcOpMode,
# Z{n}CoolingOpMode). Older ebusd-configuration files use off/auto/day/night, the
# TypeSpec-based ones (15.ctlv2/ctlv3/basv2, 2025+) use off/auto/manual.
MODE_VOCAB_DAY = "day"
MODE_VOCAB_MANUAL = "manual"

# ebusd → HA HVAC mode (heating zones: Z1OpMode, Z2OpMode, hmu/SetMode.hcmode)
EBUSD_TO_HA_HVAC = {
    "auto": "auto",
    "day": "heat",
    "manual": "heat",
    "night": "cool",
    "off": "off",
    "heat": "heat",
    "cool": "cool",
}
# HA → ebusd heating mode, per vocabulary. Cooling has its own topic
# (Z{n}OpModeCooling), so "cool" is deliberately absent here.
HA_TO_EBUSD_HVAC = {
    MODE_VOCAB_DAY: {"auto": "auto", "heat": "day", "off": "off"},
    MODE_VOCAB_MANUAL: {"auto": "auto", "heat": "manual", "off": "off"},
}
# HA → ebusd cooling mode (Z{n}OpModeCooling): day/manual = manual, auto = scheduled.
HA_TO_EBUSD_COOLING = {
    MODE_VOCAB_DAY: {"auto": "auto", "cool": "day", "off": "off"},
    MODE_VOCAB_MANUAL: {"auto": "auto", "cool": "manual", "off": "off"},
}

# Whether zones offer cooling (heat/cool target range and the cool HVAC mode).
# "auto" decides from what the system reports (Hc{n}CoolingEnabled, YieldCooling, ...).
CONF_COOLING = "cooling"
COOLING_AUTO = "auto"
COOLING_ENABLED = "enabled"
COOLING_DISABLED = "disabled"
COOLING_OPTIONS = [COOLING_AUTO, COOLING_ENABLED, COOLING_DISABLED]
DEFAULT_COOLING = COOLING_AUTO

# Z{n}Status values of the newer controller definitions (Values_zonestatus3).
# When a zone reports one of them it decides the Boost/Away presets, instead of
# the quick veto and holiday dates.
ZONE_STATUS_VALUES = frozenset({"auto", "ventilation", "veto", "holidayaway", "load", "off"})
ZONE_STATUS_BOOST = "veto"
ZONE_STATUS_AWAY = "holidayaway"
# Z{n}SFMode (special function) value of an active quick veto; "auto" = none.
# Writing "auto" ends a quick veto right away.
ZONE_SF_MODE_VETO = "veto"
ZONE_SF_MODE_NONE = "auto"
# Zone states in which the zone does not heat, whatever its target says.
ZONE_STATUS_PAUSED = frozenset({"off", "ventilation"})


def zone_status(value: object) -> str | None:
    """Return a recognised Z{n}Status value, or None."""
    text = str(value).strip().lower() if value is not None else ""
    return text if text in ZONE_STATUS_VALUES else None


def zone_boost(status: str | None, sf_mode: str | None) -> bool | None:
    """Whether a quick veto runs, from Z{n}Status or Z{n}SFMode; None when unknown.

    Both beat the quick veto end date and time, which the controller leaves at
    their old values when a quick veto is ended early.
    """
    if status is not None:
        return status == ZONE_STATUS_BOOST
    if sf_mode is not None:
        return sf_mode == ZONE_SF_MODE_VETO
    return None


def zone_away(status: str | None) -> bool | None:
    """Whether the zone is on holiday, from Z{n}Status; None when unknown."""
    return None if status is None else status == ZONE_STATUS_AWAY


# ebusd → HA water heater operation modes (HwcOpMode), per vocabulary
HWC_OPERATION_MODES = {
    MODE_VOCAB_DAY: ["auto", "day", "off"],
    MODE_VOCAB_MANUAL: ["auto", "manual", "off"],
}

# Map RunDataStatuscode values from ebusd/hmu to HA HVAC action.
_STAT_HVAC_ACTION_HEATING = frozenset(
    {
        "heat_compressor_active",
        "heat_prerun",
        "heat_overrun",
        "heat_immersion_heater_active",
    }
)
_STAT_HVAC_ACTION_COOLING = frozenset(
    {
        "cool_compressor_active",
        "cool_prerun",
        "cool_overrun",
    }
)

# RunDataStatuscode values while the heat pump loads the hot water cylinder.
_STAT_HWC_ACTIVE = frozenset({"hwc_compressor_active", "hwc_immersion_heater_active"})


def heat_pump_activity(compressor_state: str | None, status: str | None) -> tuple[bool, bool]:
    """Return (heating, cooling) for the zones of a heat pump.

    *compressor_state* is ``Status01.pumpstate`` (off/on/overrun/hwc). The system
    controller reads it every few seconds, so it is current, while the polled
    *status* (``RunDataStatuscode``) can be minutes old. The compressor state
    decides whether the heat pump heats; the status code tells heating from
    cooling and covers the backup heater, which runs without the compressor.
    Without a compressor state, the status code alone decides.
    """
    if compressor_state is None:
        return status in _STAT_HVAC_ACTION_HEATING, status in _STAT_HVAC_ACTION_COOLING
    if compressor_state == "hwc":
        # The compressor loads the hot water cylinder; the zones get nothing.
        return False, False
    cooling = status in _STAT_HVAC_ACTION_COOLING
    heating = not cooling and (
        compressor_state == "on"
        or (compressor_state == "overrun" and status in _STAT_HVAC_ACTION_HEATING)
        or status == "heat_immersion_heater_active"
    )
    return heating, cooling


def hwc_loading(compressor_state: str | None, status: str | None) -> bool | None:
    """Return whether the heat pump loads the hot water cylinder, None when unknown.

    Same sources as heat_pump_activity(): the compressor state when known, the
    status code for the backup heater and as fallback.
    """
    if compressor_state == "hwc" or status == "hwc_immersion_heater_active":
        return True
    if compressor_state is not None:
        return False
    if status is None:
        return None
    return status in _STAT_HWC_ACTIVE


# Common ebusd device names to probe for discovery priming.
# Sending ?1 to these names is harmless (unknown names are silently ignored).
# Additional names are primed on demand as soon as ebusd publishes anything
# for them (see EbusdCoordinator._handle_message), so systems with other
# circuit names still discover entities. Solar/PV circuits are intentionally
# not included.
DISCOVERY_DEVICE_NAMES = [
    "ctlv3",
    "ctlv2",
    "hmu",
    "hmux0",
    "hmu0",
    "bai",
    "bai00",
    "700",
    "720",
    "vr_70",
    "vr_71",
    "vwz",
    "vwzio",
]

# ebusd meta-devices that never own entities of their own.
META_DEVICE_NAMES = frozenset({"global", "broadcast"})

# ebusd topics primed during discovery (minimal set used to trigger _analyze).
_DISCOVERY_TOPICS_SENSORS = [
    "DisplayedOutsideTemp",
    "OutsideTempAvg",
    "MaxRoomHumidity",
    "PowerConsumptionHmu",
    "CurrentConsumedPower",
    "CurrentYieldPower",
    "GreenIQ",
    "RoomTemp",
    "RoomHumidity",
    *[f"VR92Addr{n}Room{kind}" for n in range(1, 8) for kind in ("Temp", "Humidity")],
    "SilentTimer_Timeslots",
    "SilentTimer_Timeframes",
]

# ebusd topics primed during discovery for each zone (n = 1..max_zones).
_DISCOVERY_TOPICS_ZONE_SENSORS = ["Z{n}RoomHumidity", "z{n}RoomHumidity"]

# Cooling topics primed during discovery for each zone.
_DISCOVERY_TOPICS_ZONE_COOLING = [
    "Z{n}OpModeCooling",
    "Z{n}CoolingOpMode",
    "z{n}OpModeCooling",
]

# Cooling-season date topics (not zone-numbered).
_DISCOVERY_TOPICS_COOLING = [
    "CoolingStartDate",
    "CoolingEndDate",
]

# ebusd device ID -> human-readable label, used to build device_name.
# Keys are lower-cased device IDs. Unknown IDs fall back to device_id.upper().
DEVICE_TYPE_LABELS: dict[str, str] = {
    "hmu": "Heat Pump",
    "hmux0": "Heat Pump",
    "hmu0": "Heat Pump",
    "bai": "Boiler",
    "bai00": "Boiler",
    "ctlv2": "Controller",
    "ctlv3": "Controller",
    "700": "Controller",
    "720": "Controller",
    "pms": "Solar",
    "vr_70": "Mixer Module",
    "vr_71": "Mixer Module",
    "vwz": "Zone Module",
    "vwzio": "Zone Module",
}

# Minimal topic set needed to trigger entity discovery in _analyze().
# Once entities are discovered, their messages get a poll priority via _prime_values().
_DISCOVERY_TOPICS_HWC = [
    "HwcOpMode",
    "HwcTempDesired",
    "HwcTimer_Timeframes",
    "HwcTimer_Timeslots",
    "CcTimer_Timeframes",
    "CcTimer_Timeslots",
]
_DISCOVERY_TOPICS_PRESSURE = ["WaterPressure"]
_DISCOVERY_TOPICS_ZONE = [
    "Z{n}OpMode",
    "Z{n}RoomTemp",
    "Z{n}Timer_Timeframes",
    "Z{n}Timer_Timeslots",
]
_DISCOVERY_TOPICS_HC = [
    "Hc{n}MinFlowTempDesired",
    "Hc{n}MinCoolTempDesired",
    "Hc{n}MinCoolingTempDesired",
]

# ebusd poll priorities sent with ?N to a message's /get topic. ebusd polls one
# message per poll interval (default 5 s); priority N is polled every Nth round.
POLL_PRIORITY_LIVE = 1
POLL_PRIORITY_SLOW = 5
# Time programs are not polled (up to 22 messages each): they are read once,
# after ebusd restarts, after own writes and every TIME_PROGRAM_REFRESH_HOURS.
TIME_PROGRAM_REFRESH_HOURS = 1

# ebusd Values_hmucode (RunDataStatuscode), in the order of the ebusd definition.
HMU_STATUS_CODES: tuple[str, ...] = (
    "frost_protect",
    "standby",
    "heat_compressor_shutdown",
    "heat_compressor_blocked",
    "heat_prerun",
    "heat_compressor_active",
    "heat_overrun",
    "cool_compressor_shutdown",
    "cool_compressor_blocked",
    "cool_prerun",
    "cool_compressor_active",
    "cool_overrun",
    "heat_immersion_heater_active",
    "hwc_compressor_blocked",
    "hwc_prerun",
    "hwc_compressor_active",
    "hwc_immersion_heater_active",
    "hwc_overrun",
    "heat_immersion_heater_shutdown",
    "heat_immersion_heater_blocked",
    "hwc_immersion_heater_shutdown",
    "hwc_immersion_heater_blocked",
    "air_purging_program_active",
    "compressor_oil_heating_active",
    "fan1_blocked",
    "fan1_airinlet_too_high",
    "fan1_airinlet_too_low",
    "fan2_blocked",
    "building_circuit_flow_too_low",
    "building_circuit_pump_fault",
    "frequency_converter_fault_compressor",
    "frequency_converter_fault_mains_voltage",
    "frequency_converter_fault_overheating",
    "deicing_time_too_long",
    "deicing_flow_temp_too_low",
    "compressor_outlet_temp_too_high",
    "hot_gas_temp_switch_open",
    "fan1_wind",
    "fan2_wind",
    "current_limt_active",
    "high_pressure_switch_open",
    "compressor_outlet_temp_too_high_1",
    "evaporation_temp_too_low",
    "condensation_temp_too_low",
    "evaporation_temp_too_high",
    "condensation_temp_too_high",
    "building_circuit_return_temp_too_low",
    "building_circuit_return_temp_too_high",
    "immersion_heater_flow_temp_too_high",
    "deicing_active",
    "frequency_converter_fault",
    "connection_fault_frequency_converter",
    "four_port_valve_position_fault",
)

# ebusd Values_pumpstate (Status01.pumpstate). On a heat pump: on = compressor
# on for heating, hwc = compressor on for hot water (cylinder loading).
PUMP_STATES: tuple[str, ...] = ("off", "on", "overrun", "hwc")
