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

# ebusd → HA HVAC mode (heating zones: Z1OpMode, Z2OpMode, hmu/SetMode.hcmode)
EBUSD_TO_HA_HVAC = {
    "auto": "auto",
    "day": "heat",
    "night": "cool",
    "off": "off",
    "heat": "heat",
    "cool": "cool",
}
# HA → ebusd heating mode. Cooling has its own topic (Z{n}OpModeCooling),
# so "cool" is deliberately absent here.
HA_TO_EBUSD_HVAC = {
    "auto": "auto",
    "heat": "day",
    "off": "off",
}
# HA → ebusd cooling mode (Z{n}OpModeCooling): day = manual, auto = scheduled.
HA_TO_EBUSD_COOLING = {
    "auto": "auto",
    "cool": "day",
    "off": "off",
}

# Whether zones offer cooling (heat/cool target range and the cool HVAC mode).
# "auto" decides from what the system reports (Hc{n}CoolingEnabled, YieldCooling, ...).
CONF_COOLING = "cooling"
COOLING_AUTO = "auto"
COOLING_ENABLED = "enabled"
COOLING_DISABLED = "disabled"
COOLING_OPTIONS = [COOLING_AUTO, COOLING_ENABLED, COOLING_DISABLED]
DEFAULT_COOLING = COOLING_AUTO

# ebusd → HA water heater operation modes (HwcOpMode)
HWC_OPERATION_MODES = ["auto", "day", "off"]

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
]

# ebusd topics primed during discovery for each zone (n = 1..max_zones).
_DISCOVERY_TOPICS_ZONE_SENSORS = ["Z{n}RoomHumidity", "z{n}RoomHumidity"]

# Cooling topics primed during discovery for each zone.
_DISCOVERY_TOPICS_ZONE_COOLING = [
    "Z{n}OpModeCooling",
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
    "vr_70": "Mixer Module",
    "vr_71": "Mixer Module",
    "vwz": "Zone Module",
    "vwzio": "Zone Module",
}

# Minimal topic set needed to trigger entity discovery in _analyze().
# Once entities are discovered, full priming kicks in via _prime_values().
_DISCOVERY_TOPICS_HWC = ["HwcOpMode", "HwcTempDesired", "HwcTimer_Timeframes", "CcTimer_Timeframes"]
_DISCOVERY_TOPICS_PRESSURE = ["WaterPressure"]
_DISCOVERY_TOPICS_ZONE = ["Z{n}OpMode", "Z{n}RoomTemp", "Z{n}Timer_Timeframes"]
_DISCOVERY_TOPICS_HC = [
    "Hc{n}MinFlowTempDesired",
    "Hc{n}MinCoolTempDesired",
    "Hc{n}MinCoolingTempDesired",
]
