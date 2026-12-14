"""Discover ebusd devices from MQTT topic data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .const import (
    DEVICE_TYPE_LABELS,
    HMU_STATUS_CODES,
    HWC_OPERATION_MODES,
    META_DEVICE_NAMES,
    MODE_VOCAB_DAY,
    MODE_VOCAB_MANUAL,
    POLL_PRIORITY_LIVE,
    POLL_PRIORITY_SLOW,
    PUMP_STATES,
)

# DiscoveredSensor.kind
SENSOR_KIND_NUMERIC = "numeric"
SENSOR_KIND_ENUM = "enum"
# Binary problem sensor: on while any field of an ebusd error list is set.
SENSOR_KIND_FAULT = "fault"


@dataclass
class TopicConfig:
    """How to read/write a single value over MQTT."""

    read_topic: str
    # dot-notation path into the JSON payload, e.g. "value.value" or "hcmode.value"
    field: str
    write_topic: str | None = None
    # for multi-field write payloads: the key to wrap the value in, e.g. "hcmode"
    write_key: str | None = None
    # for multi-field write payloads made of several values (e.g. a date split
    # into day/month/year): field names in payload order.  When set, writes are
    # JSON objects instead of scalars.
    write_fields: tuple[str, ...] | None = None


@dataclass
class DiscoveredClimate:
    device_id: str
    key: str  # stable identifier for unique_id (device_id + zone), never changes
    name: str
    mode: TopicConfig
    hvac_modes: list[str]
    current_temperature: TopicConfig | None = None
    target_temperature: TopicConfig | None = None
    target_temperature_high: TopicConfig | None = None
    target_temperature_low: TopicConfig | None = None
    holiday_start: TopicConfig | None = None
    holiday_end: TopicConfig | None = None
    holiday_start_time: TopicConfig | None = None
    holiday_end_time: TopicConfig | None = None
    quick_veto_temp: TopicConfig | None = None
    quick_veto_duration: TopicConfig | None = None
    quick_veto_end_date: TopicConfig | None = None
    quick_veto_end_time: TopicConfig | None = None
    has_quick_veto: bool = False
    zone: int = 1
    # Z{n}Status (newer definitions): veto, holidayaway, off, ...; always set to the
    # canonical topic, has_zone_status tells whether ebusd published it.
    zone_status: TopicConfig | None = None
    has_zone_status: bool = False
    # Z{n}ActualRoomTempDesired / Z{n}TempDesired: the target the zone works with now.
    effective_target: TopicConfig | None = None
    # Z{n}SFMode: "veto" while a quick veto runs; writing "auto" ends it.
    sf_mode: TopicConfig | None = None
    run_data_status: TopicConfig | None = None
    # Status01.pumpstate of the heat pump: current compressor state (see heat_pump_activity).
    compressor_state: TopicConfig | None = None
    hc_status: TopicConfig | None = None
    # Cooling: separate op-mode topic plus the "manual cooling for several days"
    # date window (CoolingStartDate / CoolingEndDate).
    mode_cooling: TopicConfig | None = None
    cooling_start: TopicConfig | None = None
    cooling_end: TopicConfig | None = None
    cooling: bool = True
    # "day" (older ebusd definitions) or "manual" (TypeSpec-based definitions)
    mode_vocab: str = MODE_VOCAB_DAY
    min_temp: float = 5.0
    max_temp: float = 30.0
    temp_step: float = 0.5
    # Device-grouping fields (populated by _analyze)
    device_key: str = ""
    device_name: str = ""
    parent_key: str = ""
    manufacturer: str = ""
    model: str = ""
    sw_version: str = ""
    hw_version: str = ""


@dataclass
class DiscoveredFlowTempRange:
    device_id: str
    key: str
    name: str
    min_flow_temp: TopicConfig  # Hc{n}MinFlowTempDesired
    max_flow_temp: TopicConfig  # Hc{n}MaxFlowTempDesired
    current_flow_temp: TopicConfig | None = None  # Hc{n}FlowTemp
    run_data_status: TopicConfig | None = None
    min_temp: float = 15.0
    max_temp: float = 90.0
    temp_step: float = 1.0
    # Device-grouping fields (populated by _analyze)
    device_key: str = ""
    device_name: str = ""
    parent_key: str = ""
    manufacturer: str = ""
    model: str = ""
    sw_version: str = ""
    hw_version: str = ""


@dataclass
class DiscoveredCoolTempLimit:
    device_id: str
    key: str
    name: str
    cool_temp: TopicConfig  # Hc{n}MinCoolTempDesired
    run_data_status: TopicConfig | None = None
    min_temp: float = 15.0
    max_temp: float = 75.0
    temp_step: float = 1.0
    # Device-grouping fields (populated by _analyze)
    device_key: str = ""
    device_name: str = ""
    parent_key: str = ""
    manufacturer: str = ""
    model: str = ""
    sw_version: str = ""
    hw_version: str = ""


@dataclass
class DiscoveredSensor:
    """Generic sensor: numeric (pressure, energy, power, COP, ...), enum or fault."""

    device_id: str
    key: str
    name: str
    topic: TopicConfig
    device_class: str | None
    state_class: str | None
    unit: str | None
    unique_id_prefix: str
    kind: str = SENSOR_KIND_NUMERIC
    options: tuple[str, ...] | None = None
    entity_category: str | None = None
    enabled_default: bool = True
    # ebusd poll priority for the read topic, see POLL_PRIORITY_*.
    poll_priority: int = POLL_PRIORITY_LIVE
    translation_key: str | None = None
    # Device-grouping fields (populated by _analyze)
    device_key: str = ""
    device_name: str = ""
    parent_key: str = ""
    manufacturer: str = ""
    model: str = ""
    sw_version: str = ""
    hw_version: str = ""


@dataclass
class DiscoveredWaterHeater:
    device_id: str
    key: str  # stable identifier for unique_id (device_id + hwc), never changes
    name: str
    mode: TopicConfig
    target_temperature: TopicConfig
    current_temperature: TopicConfig | None = None
    operation_modes: list[str] = field(
        default_factory=lambda: list(HWC_OPERATION_MODES[MODE_VOCAB_DAY])
    )
    mode_vocab: str = MODE_VOCAB_DAY
    sf_mode: TopicConfig | None = None
    holiday_start: TopicConfig | None = None
    holiday_end: TopicConfig | None = None
    holiday_start_time: TopicConfig | None = None
    holiday_end_time: TopicConfig | None = None
    # Heat pump state, for the "heating" attribute (see hwc_loading).
    run_data_status: TopicConfig | None = None
    compressor_state: TopicConfig | None = None
    min_temp: float = 40.0
    max_temp: float = 80.0
    temp_step: float = 1.0
    # Device-grouping fields (populated by _analyze)
    device_key: str = ""
    device_name: str = ""
    parent_key: str = ""
    manufacturer: str = ""
    model: str = ""
    sw_version: str = ""
    hw_version: str = ""


@dataclass
class DiscoveredHwcLoading:
    """Binary sensor on the Hot Water device: on while the heat pump loads the cylinder."""

    device_id: str
    key: str
    name: str
    run_data_status: TopicConfig | None = None
    compressor_state: TopicConfig | None = None
    # Device-grouping fields (populated by _analyze)
    device_key: str = ""
    device_name: str = ""
    parent_key: str = ""
    manufacturer: str = ""
    model: str = ""
    sw_version: str = ""
    hw_version: str = ""


# Weekday names as used in ebusd timer message names (Z1Timer_Monday0 ...).
# Order matters: it matches the per-day fields of *Timer_Timeframes
# (slotcount = Monday, slotcount_1 = Tuesday, ..., slotcount_6 = Sunday).
TIMER_DAYS: tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
# Number of readable slot messages per day (Z1Timer_Monday0 .. Z1Timer_Monday2).
TIMER_SLOTS_PER_DAY = 3


@dataclass
class DiscoveredTimeProgram:
    """Weekly time program (Zeitprogramm) of a zone, hot water or circulation.

    Read-only: built from the ebusd ``*Timer_Timeframes`` (slot count per day)
    and ``*Timer_{Day}{slot}`` (start, end, optional temperature) messages.
    """

    device_id: str
    key: str
    name: str
    program: str  # "heating" | "hot_water" | "circulation"
    timeframes: TopicConfig
    # lower-case weekday -> TIMER_SLOTS_PER_DAY slot topics, in slot order
    slots: dict[str, list[TopicConfig]]
    has_temperature: bool = True
    # Device-grouping fields (populated by _analyze)
    device_key: str = ""
    device_name: str = ""
    parent_key: str = ""
    manufacturer: str = ""
    model: str = ""
    sw_version: str = ""
    hw_version: str = ""


@dataclass(frozen=True)
class SensorConfig:
    """Descriptor for an auto-discovered sensor.

    topic_keys: ordered tuple of MQTT topic names, first found wins.
    key: optional override for the entity key suffix (defaults to topic_keys[0].lower()).
    unique_id_prefix: prefix used to build the entity unique_id.
    device_role: when "hwc", sensor is placed on the Hot Water device (if one
        was discovered); otherwise it goes on the physical device it was found on.
    field: sub-field of a message with several fields (e.g. ``temp_1`` of
        ``Status01``). The sensor is only created once that field has a value.
    kind: numeric, enum (with options) or fault (binary problem sensor).
    poll_priority: ebusd poll priority. Live values use POLL_PRIORITY_LIVE,
        counters and messages other bus members already read use POLL_PRIORITY_SLOW.
    numeric_only: only created once the value is a number (ebusd defines the
        message, but no unit is connected otherwise).
    circuits: ebusd circuits (device IDs) the sensor belongs to. A circuit with
        sensors of its own gets only those, since its messages share names with
        other devices (``YieldTotal`` of the solar station is not the heat pump's).
    """

    topic_keys: tuple[str, ...]
    name: str
    state_class: str | None
    unit: str | None = None
    device_class: str | None = None
    key: str | None = None
    unique_id_prefix: str = "ebusd_sensor"
    device_role: str | None = None
    field: str | None = None
    kind: str = SENSOR_KIND_NUMERIC
    options: tuple[str, ...] | None = None
    entity_category: str | None = None
    enabled_default: bool = True
    poll_priority: int = POLL_PRIORITY_LIVE
    translation_key: str | None = None
    numeric_only: bool = False
    circuits: tuple[str, ...] | None = None


# ebusd circuit name of the solar station PMS02 / VPM-S
_SOLAR_CIRCUITS = ("pms",)


def _room(topic: str, name: str, key: str, humidity: bool = False) -> SensorConfig:
    """Room sensor of the controller or of a VR 92 remote control unit."""
    return SensorConfig(
        (topic,),
        name,
        "measurement",
        "%" if humidity else "°C",
        "humidity" if humidity else "temperature",
        key=key,
        poll_priority=POLL_PRIORITY_SLOW,
        numeric_only=True,
    )


def _power(topic: str, name: str) -> SensorConfig:
    return SensorConfig((topic,), name, "measurement", "kW", "power")


def _energy(topic: str, name: str) -> SensorConfig:
    return SensorConfig((topic,), name, "total_increasing", "kWh", "energy")


def _energy_hwc(topic: str, name: str) -> SensorConfig:
    return SensorConfig((topic,), name, "total_increasing", "kWh", "energy", device_role="hwc")


def _cop(topic: str, name: str) -> SensorConfig:
    return SensorConfig((topic,), name, "measurement")


def _cop_hwc(topic: str, name: str) -> SensorConfig:
    return SensorConfig((topic,), name, "measurement", device_role="hwc")


def _pressure(topics: tuple[str, ...], name: str, key: str) -> SensorConfig:
    return SensorConfig(
        topics,
        name,
        "measurement",
        "bar",
        "pressure",
        key=key,
        unique_id_prefix="ebusd_pressure",
    )


def _hours(topic: str, name: str, key: str, enabled: bool = True) -> SensorConfig:
    return SensorConfig(
        (topic,),
        name,
        "total_increasing",
        "h",
        "duration",
        key=key,
        entity_category="diagnostic",
        enabled_default=enabled,
        poll_priority=POLL_PRIORITY_SLOW,
    )


def _starts(topic: str, name: str, key: str, enabled: bool = True) -> SensorConfig:
    return SensorConfig(
        (topic,),
        name,
        "total_increasing",
        key=key,
        entity_category="diagnostic",
        enabled_default=enabled,
        poll_priority=POLL_PRIORITY_SLOW,
        translation_key="starts",
    )


def _diagnostic(
    topic: str,
    name: str,
    key: str,
    unit: str | None,
    device_class: str | None,
    translation_key: str | None = None,
) -> SensorConfig:
    """Refrigerant circuit value: diagnostic and disabled until the user enables it."""
    return SensorConfig(
        (topic,),
        name,
        "measurement",
        unit,
        device_class,
        key=key,
        entity_category="diagnostic",
        enabled_default=False,
        translation_key=translation_key,
    )


# Sensors auto-discovered when a matching ebusd topic is present.
# HA Energy dashboard compatible: cumulative kWh values use total_increasing.
# Sensors tagged device_role="hwc" are placed on the Hot Water device (if present).
_SENSOR_CONFIGS: list[SensorConfig] = [
    SensorConfig(
        ("DisplayedOutsideTemp", "OutsideTemp"),
        "Outside Temperature",
        "measurement",
        "°C",
        "temperature",
        key="outside_temperature",
    ),
    SensorConfig(
        ("OutsideTempAvg",),
        "Outside Temperature Average",
        "measurement",
        "°C",
        "temperature",
        key="outside_temperature_average",
    ),
    SensorConfig(
        ("MaxRoomHumidity",),
        "Maximum Room Humidity",
        "measurement",
        "%",
        "humidity",
        key="max_room_humidity",
    ),
    _room("RoomTemp", "Room Temperature", "room_temperature"),
    _room("RoomHumidity", "Room Humidity", "room_humidity", humidity=True),
    *[
        _room(
            f"VR92Addr{n}Room{kind}", f"Remote {n} {label}", f"vr92_{n}_{key}", kind == "Humidity"
        )
        for n in range(1, 8)
        for kind, label, key in (
            ("Temp", "Room Temperature", "room_temperature"),
            ("Humidity", "Room Humidity", "room_humidity"),
        )
    ],
    SensorConfig(
        ("GreenIQ",),
        "Green iQ",
        None,
        device_class="enum",
        key="green_iq",
        kind=SENSOR_KIND_ENUM,
        options=("off", "on"),
        poll_priority=POLL_PRIORITY_SLOW,
        translation_key="green_iq",
    ),
    _pressure(("WaterPressure", "DisplaySystemPressure"), "Water Pressure", "pressure"),
    # --- Solar station PMS02 / VPM-S (circuit pms, 06.pms) ---
    *[
        SensorConfig(
            (f"Ntc{n}Sensor",),
            name,
            "measurement",
            "°C",
            "temperature",
            key=key,
            poll_priority=POLL_PRIORITY_SLOW,
            circuits=_SOLAR_CIRCUITS,
        )
        for n, name, key in (
            (1, "Collector Flow Temperature", "solar_collector_flow_temp"),
            (2, "Collector Return Temperature", "solar_collector_return_temp"),
            (3, "Buffer Flow Temperature", "solar_buffer_flow_temp"),
            (4, "Buffer Return Temperature", "solar_buffer_return_temp"),
        )
    ],
    SensorConfig(
        ("SolPumpPower",),
        "Solar Pump Power",
        "measurement",
        "%",
        key="solar_pump_power",
        poll_priority=POLL_PRIORITY_SLOW,
        circuits=_SOLAR_CIRCUITS,
    ),
    SensorConfig(
        ("SolPumpRelay",),
        "Solar Pump",
        None,
        device_class="enum",
        key="solar_pump",
        kind=SENSOR_KIND_ENUM,
        options=("off", "on"),
        poll_priority=POLL_PRIORITY_SLOW,
        translation_key="solar_pump",
        circuits=_SOLAR_CIRCUITS,
    ),
    SensorConfig(
        ("CurrentVPMLoadingMode",),
        "Solar Loading Mode",
        None,
        device_class="enum",
        key="solar_loading_mode",
        kind=SENSOR_KIND_ENUM,
        options=tuple(str(n) for n in range(1, 8)),
        poll_priority=POLL_PRIORITY_SLOW,
        translation_key="solar_loading_mode",
        circuits=_SOLAR_CIRCUITS,
    ),
    SensorConfig(
        ("YieldCurrentDay",),
        "Solar Yield Today",
        "total_increasing",
        "kWh",
        "energy",
        key="solar_yield_today",
        poll_priority=POLL_PRIORITY_SLOW,
        circuits=_SOLAR_CIRCUITS,
    ),
    SensorConfig(
        ("YieldTotal",),
        "Solar Yield Total",
        "total_increasing",
        "kWh",
        "energy",
        key="solar_yield_total",
        poll_priority=POLL_PRIORITY_SLOW,
        circuits=_SOLAR_CIRCUITS,
    ),
    _power("PowerConsumptionHmu", "Heat Pump Electrical Power"),
    _power("CurrentConsumedPower", "Electrical Power Consumed"),
    _power("CurrentYieldPower", "Heat Power Generated"),
    _energy("TotalEnergyUsage", "Consumed Electrical Energy"),
    _energy("ConsumptionTotal", "Total Electrical Consumption"),
    _energy("YieldHc", "Heat Generated Heating"),
    _energy_hwc("YieldHwc", "Heat Generated Domestic Hot Water"),
    _energy("YieldCooling", "Heat Generated Cooling"),
    _energy("YieldTotal", "Earned Environment Energy"),
    _energy("SolarYieldTotal", "Solar Energy Generated"),
    _energy("PrEnergySumHc", "Consumed Electrical Energy Heating"),
    _energy_hwc("PrEnergySumHwc", "Consumed Electrical Energy Domestic Hot Water"),
    _energy("YieldHcDay", "Heat Generated Heating Today"),
    _energy_hwc("YieldHwcDay", "Heat Generated Domestic Hot Water Today"),
    _energy("YieldCoolDay", "Heat Generated Cooling Today"),
    _energy("YieldHcMonth", "Heat Generated Heating This Month"),
    _energy_hwc("YieldHwcMonth", "Heat Generated Domestic Hot Water This Month"),
    _energy("YieldCoolingMonth", "Heat Generated Cooling This Month"),
    _cop("CopHc", "COP Heating"),
    _cop("CopHcMonth", "COP Heating This Month"),
    _cop_hwc("CopHwc", "COP Domestic Hot Water"),
    _cop_hwc("CopHwcMonth", "COP Domestic Hot Water This Month"),
    _cop("CopCooling", "COP Cooling"),
    _cop("CopCoolingMonth", "COP Cooling This Month"),
    # --- Heat generator state (hmu; Status01 also on boilers) ---
    SensorConfig(
        ("RunDataStatuscode",),
        "Heat Pump Status",
        None,
        device_class="enum",
        key="status",
        kind=SENSOR_KIND_ENUM,
        options=HMU_STATUS_CODES,
        translation_key="heat_pump_status",
    ),
    # Status01 is read by the system controller every few seconds, so ebusd
    # mostly updates it from bus traffic; a slow poll is only a fallback.
    SensorConfig(
        ("Status01",),
        "Compressor State",
        None,
        device_class="enum",
        key="compressor_state",
        field="pumpstate",
        kind=SENSOR_KIND_ENUM,
        options=PUMP_STATES,
        poll_priority=POLL_PRIORITY_SLOW,
        translation_key="compressor_state",
    ),
    SensorConfig(
        ("Status01",),
        "Flow Temperature",
        "measurement",
        "°C",
        "temperature",
        key="flow_temperature",
        field="temp",
        poll_priority=POLL_PRIORITY_SLOW,
    ),
    SensorConfig(
        ("Status01",),
        "Return Temperature",
        "measurement",
        "°C",
        "temperature",
        key="return_temperature",
        field="temp_1",
        poll_priority=POLL_PRIORITY_SLOW,
    ),
    # The VR 921 gateway reads the error lists every minute.
    SensorConfig(
        ("Currenterror",),
        "Fault",
        None,
        device_class="problem",
        key="fault",
        kind=SENSOR_KIND_FAULT,
        poll_priority=POLL_PRIORITY_SLOW,
        unique_id_prefix="ebusd_fault",
    ),
    # --- Heat pump live values ---
    SensorConfig(
        ("RunDataCompressorSpeed",),
        "Compressor Speed",
        "measurement",
        "Hz",
        "frequency",
        key="compressor_speed",
        translation_key="compressor_speed",
    ),
    SensorConfig(
        ("CurrentCompressorUtil",),
        "Compressor Modulation",
        "measurement",
        "%",
        key="compressor_modulation",
        translation_key="compressor_modulation",
    ),
    SensorConfig(
        ("RunDataAirInletTemp",),
        "Air Inlet Temperature",
        "measurement",
        "°C",
        "temperature",
        key="air_inlet_temperature",
    ),
    SensorConfig(
        ("RunDataBuildingCPumpPower",),
        "Building Circuit Pump Power",
        "measurement",
        "%",
        key="building_pump_power",
        translation_key="building_pump_power",
    ),
    SensorConfig(
        ("BuildingCircuitFlow",),
        "Building Circuit Flow",
        "measurement",
        "L/h",
        "volume_flow_rate",
        key="building_circuit_flow",
    ),
    # --- Heat pump counters ---
    _hours("RunStatsCompressorHours", "Compressor Hours", "compressor_hours"),
    _starts("RunStatsCompressorStarts", "Compressor Starts", "compressor_starts"),
    _hours("RunStatsHMUHours", "Operating Hours", "operating_hours", enabled=False),
    _hours("RunStatsHcHours", "Operating Hours Heating", "operating_hours_heating", enabled=False),
    _hours("RunStatsHwcHours", "Operating Hours Hot Water", "operating_hours_hwc", enabled=False),
    _hours(
        "RunStatsBuildingPumpHours",
        "Building Circuit Pump Hours",
        "building_pump_hours",
        enabled=False,
    ),
    _starts(
        "RunStatsBuildingCPumpStarts",
        "Building Circuit Pump Starts",
        "building_pump_starts",
        enabled=False,
    ),
    _hours("RunStatsFan1Hours", "Fan Hours", "fan_hours", enabled=False),
    _starts("RunStatsFan1Starts", "Fan Starts", "fan_starts", enabled=False),
    _hours("RunStats4PortValveHours", "4-Port Valve Hours", "four_port_valve_hours", enabled=False),
    _starts(
        "RunStats4PortValveSwitches",
        "4-Port Valve Switches",
        "four_port_valve_switches",
        enabled=False,
    ),
    # --- Refrigerant circuit, for diagnosis ---
    _diagnostic(
        "RunDataCompressorInletTemp",
        "Compressor Inlet Temperature",
        "compressor_inlet_temperature",
        "°C",
        "temperature",
    ),
    _diagnostic(
        "RunDataCompressorOutletTemp",
        "Compressor Outlet Temperature",
        "compressor_outlet_temperature",
        "°C",
        "temperature",
    ),
    _diagnostic(
        "RunDataEEVOutletTemp",
        "Expansion Valve Outlet Temperature",
        "eev_outlet_temperature",
        "°C",
        "temperature",
    ),
    _diagnostic("RunDataHighPressure", "High Pressure", "high_pressure", "bar", "pressure"),
    _diagnostic("RunDataFan1Speed", "Fan Speed", "fan_speed", "rpm", None, "fan_speed"),
    _diagnostic(
        "RunDataEEVPositionAbs",
        "Expansion Valve Position",
        "eev_position",
        None,
        None,
        "eev_position",
    ),
    _diagnostic(
        "EnergyIntegral", "Energy Integral", "energy_integral", "°min", None, "energy_integral"
    ),
    _diagnostic(
        "CompressorBlocktime", "Compressor Block Time", "compressor_block_time", "min", "duration"
    ),
]


def _scan_field(raw: dict[str, Any], field: str) -> str | None:
    """Extract a string value from a scan message dict.

    ebusd scan payloads arrive in two formats depending on context:

    * **Flat** (raw MQTT JSON from ebusd):
      ``{"MF": "Vaillant", "ID": "HMU00", ...}``
    * **Wrapped** (after the coordinator stores the parsed payload, or when
      test fixtures reconstruct it from YAML dumps):
      ``{"MF": {"value": "Vaillant"}, "ID": {"value": "HMU00"}, ...}``

    Both are handled transparently.
    """
    val = raw.get(field)
    if val is None:
        return None
    if isinstance(val, dict):
        val = val.get("value")
    return str(val) if val is not None else None


def discover_manufacturer(by_device: dict[str, Any]) -> str | None:
    """Return the manufacturer string from any ebusd scan.* entry, or None.

    ebusd publishes scan results to ``scan.<hexaddr>`` topics.  The unnamed
    message (key ``""``) contains a dict with an ``MF`` field, e.g.
    ``{"MF": "Vaillant", "ID": "HMU00", "SW": "0607", "HW": "5103"}``.
    All devices on a Vaillant bus report the same manufacturer, so the first
    match is sufficient.
    """
    for dev, msgs in by_device.items():
        if not dev.lower().startswith("scan."):
            continue
        raw = msgs.get("")
        if isinstance(raw, dict):
            mf = _scan_field(raw, "MF")
            if mf:
                return mf
    return None


def discover_device_meta(by_device: dict[str, Any], device_id: str) -> dict[str, str]:
    """Return ``{model, sw_version, hw_version}`` for *device_id* from scan data.

    Matches a scan entry by comparing its ``ID`` field to *device_id*
    case-insensitively: accepts when one starts with the other (e.g.
    ``"HMU00"`` matches ``device_id="hmu"``).  Returns an empty dict when
    no match is found so callers can safely use ``dict.get``.
    """
    did_lower = device_id.lower()
    for dev, msgs in by_device.items():
        if not dev.lower().startswith("scan."):
            continue
        raw = msgs.get("")
        if not isinstance(raw, dict):
            continue
        scan_id = _scan_field(raw, "ID") or ""
        if not scan_id:
            continue
        if scan_id.lower().startswith(did_lower) or did_lower.startswith(scan_id.lower()):
            result: dict[str, str] = {}
            model = _scan_field(raw, "ID")
            sw = _scan_field(raw, "SW")
            hw = _scan_field(raw, "HW")
            if model:
                result["model"] = model
            if sw:
                result["sw_version"] = sw
            if hw:
                result["hw_version"] = hw
            return result
    return {}


def _get(payload: Any, dot_path: str) -> Any:
    """Extract a value from a nested dict using dot-notation path.

    Returns the payload directly when dot_path is empty (scalar value).
    """
    if not dot_path:
        return payload
    obj = payload
    for key in dot_path.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def _infer_field(payload: Any) -> str:
    """Derive dot-path from payload structure.

    Format 0 (scalar value):
        "plain_string"  or  42  →  ""

    Format 1 (scalar wrapper):
        {"value": {"value": X}}  →  "value.value"

    Format 2 (named sub-fields):
        {"fieldname": {"value": X}}  →  "fieldname.value"
    """
    if not isinstance(payload, dict):
        return "value.value" if payload is None else ""
    if "value" in payload:
        return "value.value"
    for key, val in payload.items():
        if isinstance(val, dict) and "value" in val:
            return f"{key}.value"
    return "value.value"


def _is_number(v: Any) -> bool:
    """Return True when *v* is a valid numeric temperature reading.

    Rejects None, empty strings, empty bytes, and any other non-numeric
    value that might arrive from ebusd as a placeholder or malformed payload.
    """
    try:
        float(v)
        return True
    except TypeError, ValueError:
        return False


_TRUE_VALUES = frozenset({"1", "yes", "on", "true", "enabled"})
_FALSE_VALUES = frozenset({"0", "no", "off", "false", "disabled"})


def _parse_flag(value: Any) -> bool | None:
    """Interpret an ebusd on/off style value."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in _TRUE_VALUES:
        return True
    if text in _FALSE_VALUES:
        return False
    return None


def _first_value(by_device: dict[str, dict[str, Any]], role: str, **fmt_kwargs: Any) -> Any:
    """Return the first non-null value for *role* across all devices."""
    for device_id, msgs in by_device.items():
        if device_id.lower().startswith("scan."):
            continue
        key, fld = _find_nested(msgs, role, **fmt_kwargs)
        if key is not None:
            value = _get(msgs[key], fld)
            if value is not None:
                return value
    return None


def _global_cooling(by_device: dict[str, dict[str, Any]]) -> bool | None:
    """Whether the system has cooling, from system-wide signals.

    An explicit ``ActiveCoolingEnabled`` wins.  Otherwise any sign that cooling
    has run (a positive ``YieldCooling``, ``SetMode.releasecooling`` or a
    ``cool_*`` status code) means yes; a cooling yield of exactly 0 means no.
    ``None`` means unknown.
    """
    explicit = _parse_flag(_first_value(by_device, "cooling_enabled"))
    if explicit is not None:
        return explicit
    yield_value = _first_value(by_device, "cooling_yield")
    if _is_number(yield_value) and float(yield_value) > 0:
        return True
    if _parse_flag(_first_value(by_device, "cooling_release")):
        return True
    status = _first_value(by_device, "run_data_status")
    if status is not None and str(status).startswith("cool_"):
        return True
    if _is_number(yield_value):
        return False
    return None


def _zone_cooling(
    by_device: dict[str, dict[str, Any]], zone: int, mode: str, global_cooling: bool | None
) -> bool:
    """Whether a zone offers cooling, given the configured override and signals."""
    if mode == "enabled":
        return True
    if mode == "disabled":
        return False
    explicit = _parse_flag(_first_value(by_device, "zone_cooling_enabled", n=zone))
    if explicit is not None:
        return explicit
    # Unknown keeps the behaviour before the cooling option existed: offer cooling.
    return global_cooling is not False


def _date_topic_config(
    prefix: str, device: str, msg: str, payload: Any, writable: bool = True
) -> TopicConfig:
    """Build a TopicConfig for a date message.

    ebusd publishes dates either as a structured day/month/year message or as
    a plain string.  Structured payloads are read as the raw dict and written
    as a JSON object with those three fields.
    """
    write = f"{prefix}/{device}/{msg}/set" if writable else None
    if isinstance(payload, dict):
        keys = {k.lower(): k for k in payload}
        if {"day", "month", "year"} <= set(keys):
            return TopicConfig(
                read_topic=f"{prefix}/{device}/{msg}",
                field="",
                write_topic=write,
                write_fields=(keys["day"], keys["month"], keys["year"]),
            )
    return TopicConfig(
        read_topic=f"{prefix}/{device}/{msg}",
        field=_infer_field(payload),
        write_topic=write,
    )


# Extensible key-pattern table.
# Each role maps to an ordered list of candidate key name patterns.
# "{n}" is replaced with the zone number where applicable.
# Exact match is tried first, then case-insensitive fallback.
_ROLE_PATTERNS: dict[str, list[str]] = {
    "hwc_op_mode": ["HwcOpMode", "HwcOPMode"],
    "hwc_target_temp": ["HwcTempDesired"],
    "hwc_current_temp": [
        "HwcStorageTemp",
        "HwcStorageTempBottom",
        "HwcStorageTempTop",
        "DisplayedHwcStorageTemp",
    ],
    "zone_op_mode": [
        "Z{n}OpMode",
        "z{n}OpModeHeating",
        "z{n}OpMode",
    ],
    "zone_op_mode_cooling": [
        "Z{n}OpModeCooling",
        "Z{n}CoolingOpMode",
        "z{n}OpModeCooling",
    ],
    "zone_room_temp": ["Z{n}RoomTemp", "z{n}RoomTemp"],
    "zone_room_humidity": ["Z{n}RoomHumidity", "z{n}RoomHumidity"],
    "zone_cooling_start": [
        "CoolingStartDate",
        "Z{n}CoolingStartDate",
        "z{n}CoolingStartDate",
    ],
    "zone_cooling_end": [
        "CoolingEndDate",
        "Z{n}CoolingEndDate",
        "z{n}CoolingEndDate",
    ],
    "zone_day_temp": [
        "Z{n}DayTemp",
        "Z{n}ManualTemp",
        "z{n}HeatingRoomTempDesiredManualControlled",
    ],
    "zone_cooling_temp": [
        "Z{n}CoolingTemp",
        "Z{n}CoolingManualTemp",
        "z{n}CoolingRoomTempDesiredManualControlled",
        "Z{n}CoolingTempDesired",
    ],
    "zone_night_temp": ["Z{n}NightTemp", "z{n}SetBackTemp"],
    "zone_circuit_type": ["Hc{n}CircuitType"],
    "zone_room_zone_mapping": ["Z{n}RoomZoneMapping"],
    "zone_holiday_start": [
        "Z{n}HolidayStartDate",
        "Z{n}HolidayStartPeriod",
        "z{n}HolidayStartDate",
    ],
    "zone_holiday_end": [
        "Z{n}HolidayEndDate",
        "Z{n}HolidayEndPeriod",
        "z{n}HolidayEndDate",
    ],
    "zone_quick_veto_temp": ["Z{n}QuickVetoTemp"],
    "zone_status": ["Z{n}Status"],
    "zone_sf_mode": ["Z{n}SFMode"],
    "zone_effective_target": ["Z{n}ActualRoomTempDesired", "Z{n}TempDesired"],
    "zone_quick_veto_duration": ["Z{n}QuickVetoDuration"],
    "zone_quick_veto_end_date": ["Z{n}QuickVetoEndDate"],
    "zone_quick_veto_end_time": ["Z{n}QuickVetoEndTime"],
    "zone_holiday_start_time": ["z{n}HolidayStartTime", "Z{n}HolidayStartTime"],
    "zone_holiday_end_time": ["z{n}HolidayEndTime", "Z{n}HolidayEndTime"],
    "hwc_sf_mode": ["HwcSFMode"],
    "hwc_holiday_start": ["HwcHolidayStartPeriod", "HwcHolidayStartDate"],
    "hwc_holiday_end": ["HwcHolidayEndPeriod", "HwcHolidayEndDate"],
    "hwc_holiday_start_time": ["HwcHolidayStartTime"],
    "hwc_holiday_end_time": ["HwcHolidayEndTime"],
    "run_data_status": ["RunDataStatuscode", "Statuscode"],
    "hc_status": ["Hc{n}Status"],
    "hc_min_flow_temp": ["Hc{n}MinFlowTempDesired"],
    "hc_max_flow_temp": ["Hc{n}MaxFlowTempDesired"],
    "hc_min_cool_temp": ["Hc{n}MinCoolTempDesired", "Hc{n}MinCoolingTempDesired"],
    "hc_current_flow_temp": ["Hc{n}FlowTemp", "DisplayedHc{n}FlowTemp", "Hc{n}FlowTempCurrent"],
    "zone_cooling_enabled": ["Hc{n}CoolingEnabled", "Z{n}CoolingEnabled"],
    "cooling_enabled": ["ActiveCoolingEnabled"],
    "cooling_yield": ["YieldCooling"],
    "cooling_release": ["releasecooling"],
    # Time programs (b555 messages in ctlv2 / 15.ctlv2.csv).
    # "{day}" is a TIMER_DAYS entry, "{slot}" is 0..TIMER_SLOTS_PER_DAY-1.
    "zone_timer_timeframes": ["Z{n}Timer_Timeframes", "Z{n}Timer_Timeslots"],
    "zone_timer_slot": ["Z{n}Timer_{day}{slot}"],
    "hwc_timer_timeframes": ["HwcTimer_Timeframes", "HwcTimer_Timeslots"],
    "hwc_timer_slot": ["HwcTimer_{day}{slot}"],
    "cc_timer_timeframes": ["CcTimer_Timeframes", "CcTimer_Timeslots"],
    "cc_timer_slot": ["CcTimer_{day}{slot}"],
    # Heat pump noise reduction periods (newer ctlv2/ctlv3/basv definitions)
    "silent_timer_timeframes": ["SilentTimer_Timeframes", "SilentTimer_Timeslots"],
    "silent_timer_slot": ["SilentTimer_{day}{slot}"],
}


def discovery_candidate_topics(max_zones: int) -> list[str]:
    """Return every message name discovery can use, for zones 1..max_zones.

    Entities are only discovered once ebusd has published their message, and
    ebusd only publishes a message after something requested it.  Requesting
    all candidates once lets discovery find every entity after ebusd restarts.
    """
    names: dict[str, None] = {}
    for sensor in _SENSOR_CONFIGS:
        names.update(dict.fromkeys(sensor.topic_keys))
    for patterns in _ROLE_PATTERNS.values():
        for pattern in patterns:
            if "{day}" in pattern:
                # Time program slots: the Timeframes message is enough to
                # discover the program, its slots are primed afterwards.
                continue
            if "{n}" in pattern:
                names.update(dict.fromkeys(pattern.format(n=n) for n in range(1, max_zones + 1)))
            else:
                names[pattern] = None
    return list(names)


def _resolve_key(msgs: dict[str, Any], role: str, **fmt_kwargs: Any) -> str | None:
    """Resolve a message role to an actual key present in msgs.

    Tries each pattern in order: exact match first, then case-insensitive
    fallback.  Returns the matched key (as it appears in *msgs*) or *None*.
    """
    patterns = _ROLE_PATTERNS[role]
    for pat in patterns:
        key = pat.format(**fmt_kwargs)
        if key in msgs:
            return key
    lower_map = {k.lower(): k for k in msgs}
    for pat in patterns:
        key = pat.format(**fmt_kwargs)
        if key.lower() in lower_map:
            return lower_map[key.lower()]
    return None


def _find_topic(msgs: dict[str, Any], patterns: list[str]) -> tuple[str | None, str | None]:
    """Find the first matching topic for a list of candidate names.

    Search order:
    1. Exact top-level match across all patterns (earlier patterns win).
    2. Case-insensitive top-level match across all patterns.
    3. Exact / case-insensitive sub-field inside multi-value messages.

    Returns (msg_key, field_path) or (None, None).
    """
    for pat in patterns:
        if pat in msgs:
            return pat, _infer_field(msgs[pat])
    lower_map = {k.lower(): k for k in msgs}
    for pat in patterns:
        actual = lower_map.get(pat.lower())
        if actual is not None:
            return actual, _infer_field(msgs[actual])
    for msg_name, payload in msgs.items():
        if not isinstance(payload, dict):
            continue
        low_payload = {k.lower(): k for k in payload}
        for pat in patterns:
            sub = pat if pat in payload else low_payload.get(pat.lower())
            if sub is not None:
                return msg_name, f"{sub}.value"
    return None, None


def _find_nested(
    msgs: dict[str, Any], role: str, **fmt_kwargs: Any
) -> tuple[str | None, str | None]:
    """Resolve a role to a (msg_key, field_path) pair.

    Formats each pattern in _ROLE_PATTERNS[role] with fmt_kwargs, then
    delegates to _find_topic.
    """
    patterns = [p.format(**fmt_kwargs) for p in _ROLE_PATTERNS[role]]
    return _find_topic(msgs, patterns)


def mode_vocab_from_value(value: Any) -> str | None:
    """Return the mode vocabulary an OpMode value reveals, or None.

    ``auto`` and ``off`` exist in both vocabularies and reveal nothing.
    """
    value = str(value)
    if value == MODE_VOCAB_MANUAL:
        return MODE_VOCAB_MANUAL
    if value in (MODE_VOCAB_DAY, "night"):
        return MODE_VOCAB_DAY
    return None


def _detect_mode_vocab(msgs: dict[str, Any], max_zones: int) -> str:
    """Detect whether a controller uses the day/night or the manual mode vocabulary.

    All OpMode messages of one controller come from the same definition file, so
    the answer is per device. A revealing OpMode value wins; otherwise
    Z{n}ManualTemp without Z{n}DayTemp indicates the newer definitions.
    """
    roles = [("hwc_op_mode", {})]
    for n in range(1, max_zones + 1):
        roles += [("zone_op_mode", {"n": n}), ("zone_op_mode_cooling", {"n": n})]
    for role, kwargs in roles:
        key = _resolve_key(msgs, role, **kwargs)
        if key is None:
            continue
        vocab = mode_vocab_from_value(_get(msgs[key], _infer_field(msgs[key])))
        if vocab is not None:
            return vocab
    has_manual = any(f"Z{n}ManualTemp" in msgs for n in range(1, max_zones + 1))
    has_day = any(f"Z{n}DayTemp" in msgs for n in range(1, max_zones + 1))
    if has_manual and not has_day:
        return MODE_VOCAB_MANUAL
    return MODE_VOCAB_DAY


def _topic_config(
    prefix: str,
    device: str,
    msg: str,
    field: str,
    writable: bool = True,
    write_key: str | None = None,
) -> TopicConfig:
    read = f"{prefix}/{device}/{msg}"
    write = f"{read}/set" if writable else None
    return TopicConfig(read_topic=read, field=field, write_topic=write, write_key=write_key)


def payload_values(payload: Any) -> list[Any]:
    """Return the field values of a multi-field ebusd payload, in field order.

    Handles both JSON layouts ebusd uses for multi-field messages:

    * named fields: ``{"htm": {"value": "07:00"}, "htm_1": {"value": "20:30"}}``
    * indexed fields: ``{"0": {"name": "slotCount", "value": 1}, "1": {...}}``
    """
    if not isinstance(payload, dict):
        return []
    items = list(payload.items())
    if items and all(k.isdigit() for k, _ in items):
        items.sort(key=lambda kv: int(kv[0]))
    return [v.get("value") if isinstance(v, dict) else v for _, v in items]


def _discover_time_program(
    msgs: dict[str, Any],
    prefix: str,
    device_id: str,
    kind: str,
    **fmt_kwargs: Any,
) -> tuple[TopicConfig, dict[str, list[TopicConfig]]] | None:
    """Resolve the timeframes + slot topics for one time program.

    *kind* is the role prefix ("zone", "hwc", "cc" or "silent").  Returns ``None`` when
    neither the Timeframes message nor any slot message is present on the
    device.  Slot messages not received yet fall back to their canonical names
    so they can be primed (requested via ``/get``) and subscribed to.
    """
    tf_role = f"{kind}_timer_timeframes"
    slot_role = f"{kind}_timer_slot"
    tf_key = _resolve_key(msgs, tf_role, **fmt_kwargs)
    slots: dict[str, list[TopicConfig]] = {}
    any_slot = False
    for day in TIMER_DAYS:
        day_slots: list[TopicConfig] = []
        for slot in range(TIMER_SLOTS_PER_DAY):
            key = _resolve_key(msgs, slot_role, day=day, slot=slot, **fmt_kwargs)
            any_slot = any_slot or key is not None
            name = key or _ROLE_PATTERNS[slot_role][0].format(day=day, slot=slot, **fmt_kwargs)
            day_slots.append(_topic_config(prefix, device_id, name, "", writable=False))
        slots[day.lower()] = day_slots
    if tf_key is None and not any_slot:
        return None
    tf_name = tf_key or _ROLE_PATTERNS[tf_role][0].format(**fmt_kwargs)
    return _topic_config(prefix, device_id, tf_name, "", writable=False), slots


def _analyze(
    by_device: dict[str, dict[str, Any]],
    prefix: str,
    display_name: str = "Vaillant",
    max_zones: int = 4,
    zones_with_temp_only: bool = True,
    cooling_mode: str = "auto",
) -> list[
    DiscoveredClimate
    | DiscoveredWaterHeater
    | DiscoveredSensor
    | DiscoveredFlowTempRange
    | DiscoveredCoolTempLimit
    | DiscoveredHwcLoading
    | DiscoveredTimeProgram
]:
    """Build a list of discovered entities from per-device message dicts."""
    entities: list[
        DiscoveredClimate
        | DiscoveredWaterHeater
        | DiscoveredSensor
        | DiscoveredFlowTempRange
        | DiscoveredCoolTempLimit
        | DiscoveredHwcLoading
        | DiscoveredTimeProgram
    ] = []

    # Resolve run_data_status once across all devices (e.g. RunDataStatuscode lives on hmu,
    # not on the zone controller).
    _rs_device: str | None = None
    _rs_msg: str | None = None
    _rs_field: str | None = None
    for _d_id, _d_msgs in by_device.items():
        _rs_key, _rs_fld = _find_nested(_d_msgs, "run_data_status")
        if _rs_key is not None:
            _rs_device, _rs_msg, _rs_field = _d_id, _rs_key, _rs_fld
            break
    run_data_status_cfg = (
        _topic_config(prefix, _rs_device, _rs_msg, _rs_field, writable=False)
        if _rs_device and _rs_msg
        else None
    )
    # Compressor state (Status01.pumpstate) of the same heat pump. On a boiler,
    # pumpstate is the heating pump, so it is only used next to a status code.
    compressor_state_cfg: TopicConfig | None = None
    if _rs_device:
        _rs_msgs = by_device[_rs_device]
        _s01 = next((k for k in _rs_msgs if k.lower() == "status01"), None)
        if _s01 is not None and _get(_rs_msgs[_s01], "pumpstate.value") is not None:
            compressor_state_cfg = _topic_config(
                prefix, _rs_device, _s01, "pumpstate.value", writable=False
            )

    # Resolve hwc owner once (mirrors run_data_status pattern): find the device
    # that has HwcOpMode + HwcTempDesired so DHW energy sensors can be grouped
    # onto the same Hot Water sub-device as the water heater entity.
    _hwc_owner: str | None = None
    for _d_id, _d_msgs in by_device.items():
        if _d_id.lower().startswith("scan."):
            continue
        if _resolve_key(_d_msgs, "hwc_op_mode") and _resolve_key(_d_msgs, "hwc_target_temp"):
            _hwc_owner = _d_id
            break

    # Discover manufacturer once (all devices on a Vaillant bus share the same MF).
    _mf = discover_manufacturer(by_device)
    _global_cool = _global_cooling(by_device)
    _outdoor_found = False

    for device_id, msgs in by_device.items():
        # Skip ebusd meta-devices that carry no heating entities.
        if device_id.lower().startswith("scan.") or device_id.lower() in META_DEVICE_NAMES:
            continue

        # Per-device hardware metadata (model, sw/hw version) from scan data.
        _meta = discover_device_meta(by_device, device_id)
        _manufacturer = _mf or ""
        _model = _meta.get("model", "")
        _sw = _meta.get("sw_version", "")
        _hw = _meta.get("hw_version", "")
        _vocab = _detect_mode_vocab(msgs, max_zones)

        # --- Water heater: HwcOpMode + HwcTempDesired required ---
        hwc_op_key = _resolve_key(msgs, "hwc_op_mode")
        hwc_target_key = _resolve_key(msgs, "hwc_target_temp")
        if hwc_op_key and hwc_target_key:
            hwc_current_key = _resolve_key(msgs, "hwc_current_temp") or "HwcStorageTemp"
            hwc_h_start_key, hwc_h_start_field = _find_nested(msgs, "hwc_holiday_start")
            hwc_h_end_key, hwc_h_end_field = _find_nested(msgs, "hwc_holiday_end")
            hwc_h_st_key, hwc_h_st_field = _find_nested(msgs, "hwc_holiday_start_time")
            hwc_h_et_key, hwc_h_et_field = _find_nested(msgs, "hwc_holiday_end_time")
            hwc_sf_key = _resolve_key(msgs, "hwc_sf_mode")
            entities.append(
                DiscoveredWaterHeater(
                    device_id=device_id,
                    key=f"{device_id}_hwc",
                    name=f"{display_name} Hot Water",
                    mode=_topic_config(
                        prefix, device_id, hwc_op_key, _infer_field(msgs[hwc_op_key])
                    ),
                    target_temperature=_topic_config(
                        prefix, device_id, hwc_target_key, _infer_field(msgs[hwc_target_key])
                    ),
                    current_temperature=_topic_config(
                        prefix,
                        device_id,
                        hwc_current_key,
                        _infer_field(msgs.get(hwc_current_key)),
                        writable=False,
                    ),
                    operation_modes=list(HWC_OPERATION_MODES[_vocab]),
                    mode_vocab=_vocab,
                    sf_mode=(
                        _topic_config(prefix, device_id, hwc_sf_key, _infer_field(msgs[hwc_sf_key]))
                        if hwc_sf_key
                        else None
                    ),
                    holiday_start=_topic_config(
                        prefix,
                        device_id,
                        hwc_h_start_key or "HwcHolidayStartPeriod",
                        hwc_h_start_field or "value.value",
                    ),
                    holiday_end=_topic_config(
                        prefix,
                        device_id,
                        hwc_h_end_key or "HwcHolidayEndPeriod",
                        hwc_h_end_field or "value.value",
                    ),
                    holiday_start_time=(
                        _topic_config(
                            prefix, device_id, hwc_h_st_key, hwc_h_st_field, writable=False
                        )
                        if hwc_h_st_key
                        else None
                    ),
                    holiday_end_time=(
                        _topic_config(
                            prefix, device_id, hwc_h_et_key, hwc_h_et_field, writable=False
                        )
                        if hwc_h_et_key
                        else None
                    ),
                    run_data_status=run_data_status_cfg,
                    compressor_state=compressor_state_cfg,
                    device_key=f"{device_id}_hwc",
                    device_name=f"{display_name} Hot Water",
                    parent_key=prefix,
                    manufacturer=_manufacturer,
                    model=_model,
                    sw_version=_sw,
                    hw_version=_hw,
                )
            )

        # --- Hot water + circulation time programs (HwcTimer_*, CcTimer_*) ---
        # Placed on the Hot Water device, so they wait until it is discovered:
        # created earlier, their entity IDs would carry another device's name.
        _tp_dev_key = f"{_hwc_owner}_hwc"
        _tp_dev_name = f"{display_name} Hot Water"
        for kind, program, label, has_temp in (
            ("hwc", "hot_water", "Hot Water", True),
            ("cc", "circulation", "Circulation", False),
        ):
            if _hwc_owner is None:
                break
            found = _discover_time_program(msgs, prefix, device_id, kind)
            if found is None:
                continue
            tf_cfg, slot_cfgs = found
            if kind == "cc":
                # No circulation pump configured: every day has 0 slots.
                counts = payload_values(msgs.get(tf_cfg.read_topic.rsplit("/", 1)[1]))
                if counts and all(c == 0 for c in counts):
                    continue
            entities.append(
                DiscoveredTimeProgram(
                    device_id=device_id,
                    key=f"{device_id}_{kind}_timer",
                    # On the Hot Water device: "Hot Water" would repeat the device name.
                    name="Time Program" if kind == "hwc" else f"{label} Time Program",
                    program=program,
                    timeframes=tf_cfg,
                    slots=slot_cfgs,
                    has_temperature=has_temp,
                    device_key=_tp_dev_key,
                    device_name=_tp_dev_name,
                    parent_key=prefix,
                    manufacturer=_manufacturer,
                    model=_model,
                    sw_version=_sw,
                    hw_version=_hw,
                )
            )

        # --- Noise reduction periods of the heat pump (SilentTimer_*), on the controller ---
        # Only once the Timeslots message arrived: the slot messages alone are also
        # defined on controllers without a heat pump.
        if _resolve_key(msgs, "silent_timer_timeframes") is not None:
            found = _discover_time_program(msgs, prefix, device_id, "silent")
            if found is not None:
                tf_cfg, slot_cfgs = found
                entities.append(
                    DiscoveredTimeProgram(
                        device_id=device_id,
                        key=f"{device_id}_silent_timer",
                        name="Noise Reduction Time Program",
                        program="noise_reduction",
                        timeframes=tf_cfg,
                        slots=slot_cfgs,
                        has_temperature=False,
                        device_key=device_id,
                        device_name=(
                            f"{display_name} "
                            f"{DEVICE_TYPE_LABELS.get(device_id.lower(), device_id.upper())}"
                        ),
                        parent_key=prefix,
                        manufacturer=_manufacturer,
                        model=_model,
                        sw_version=_sw,
                        hw_version=_hw,
                    )
                )

        # Heating circuit flow temperature range:
        # Hc{n}MinFlowTempDesired + Hc{n}MaxFlowTempDesired
        for hc in range(1, max_zones + 1):
            min_key = _resolve_key(msgs, "hc_min_flow_temp", n=hc)
            max_key = _resolve_key(msgs, "hc_max_flow_temp", n=hc)
            if not min_key or not max_key:
                continue
            cur_key, cur_field = _find_nested(msgs, "hc_current_flow_temp", n=hc)
            if zones_with_temp_only:
                if not cur_key or not _is_number(_get(msgs.get(cur_key), cur_field)):
                    continue
            entities.append(
                DiscoveredFlowTempRange(
                    device_id=device_id,
                    key=f"{device_id}_hc{hc}_flow_temp",
                    name=f"{display_name} Circuit {hc} Heating Flow Temperature",
                    min_flow_temp=_topic_config(
                        prefix, device_id, min_key, _infer_field(msgs[min_key])
                    ),
                    max_flow_temp=_topic_config(
                        prefix, device_id, max_key, _infer_field(msgs[max_key])
                    ),
                    current_flow_temp=(
                        _topic_config(prefix, device_id, cur_key, cur_field, writable=False)
                        if cur_key
                        else None
                    ),
                    run_data_status=run_data_status_cfg,
                    device_key=f"{device_id}_hc{hc}",
                    device_name=f"{display_name} Circuit {hc}",
                    parent_key=prefix,
                    manufacturer=_manufacturer,
                    model=_model,
                    sw_version=_sw,
                    hw_version=_hw,
                )
            )

        # --- Heating circuit min cooling temperature: Hc{n}MinCoolTempDesired ---
        for hc in range(1, max_zones + 1):
            cool_key = _resolve_key(msgs, "hc_min_cool_temp", n=hc)
            if not cool_key:
                continue
            if zones_with_temp_only:
                _cur_key, _cur_field = _find_nested(msgs, "hc_current_flow_temp", n=hc)
                if not _cur_key or not _is_number(_get(msgs.get(_cur_key), _cur_field)):
                    continue
            entities.append(
                DiscoveredCoolTempLimit(
                    device_id=device_id,
                    key=f"{device_id}_hc{hc}_cool_temp",
                    name=f"{display_name} Circuit {hc} Min Cooling Temperature",
                    cool_temp=_topic_config(
                        prefix, device_id, cool_key, _infer_field(msgs[cool_key])
                    ),
                    run_data_status=run_data_status_cfg,
                    device_key=f"{device_id}_hc{hc}",
                    device_name=f"{display_name} Circuit {hc}",
                    parent_key=prefix,
                    manufacturer=_manufacturer,
                    model=_model,
                    sw_version=_sw,
                    hw_version=_hw,
                )
            )

        # --- Zone-based heating: Z{n}OpMode + live Z{n}RoomTemp value required ---
        for zone in range(1, max_zones + 1):
            op_key = _resolve_key(msgs, "zone_op_mode", n=zone)
            room_key = _resolve_key(msgs, "zone_room_temp", n=zone)
            if not op_key or not room_key:
                continue
            room_field = _infer_field(msgs.get(room_key))
            room_val = _get(msgs.get(room_key), room_field)
            if zones_with_temp_only:
                if not _is_number(room_val):  # require a real numeric temperature reading
                    continue
            elif room_val is None:  # legacy max_zones behavior: skip only if no value at all
                continue

            ct_key = _resolve_key(msgs, "zone_circuit_type", n=zone)
            if ct_key:
                ct_field = _infer_field(msgs[ct_key])
                if _get(msgs[ct_key], ct_field) == "inactive":
                    continue

            zrm_key = _resolve_key(msgs, "zone_room_zone_mapping", n=zone)
            if zrm_key:
                zrm_field = _infer_field(msgs[zrm_key])
                if _get(msgs[zrm_key], zrm_field) == "none":
                    continue

            cooling = _zone_cooling(by_device, zone, cooling_mode, _global_cool)
            cooling_mode_key = _resolve_key(msgs, "zone_op_mode_cooling", n=zone)
            hvac_modes = ["auto", "heat", "off"]
            if cooling:
                hvac_modes.insert(2, "cool")

            day_key = _resolve_key(msgs, "zone_day_temp", n=zone)
            # A stale Z{n}DayTemp may linger after switching to the newer
            # definitions; prefer Z{n}ManualTemp when the controller speaks "manual".
            if _vocab == MODE_VOCAB_MANUAL and f"Z{zone}ManualTemp" in msgs:
                day_key = f"Z{zone}ManualTemp"
            eff_key = _resolve_key(msgs, "zone_effective_target", n=zone)
            if eff_key and not _is_number(_get(msgs[eff_key], _infer_field(msgs[eff_key]))):
                eff_key = None
            if day_key is None and eff_key is not None:
                # Some controllers leave Z{n}DayTemp empty (ebusd publishes nothing):
                # show the effective target instead. Setting it starts a quick veto.
                day_key = eff_key
            cooling_key = _resolve_key(msgs, "zone_cooling_temp", n=zone)
            night_key = _resolve_key(msgs, "zone_night_temp", n=zone)
            if not cooling:
                # Without cooling a heat/cool range is meaningless: one target only.
                cooling_key = None
                night_key = None

            current_temp = (
                _topic_config(prefix, device_id, room_key, room_field, writable=False)
                if room_key
                else None
            )

            if day_key and cooling_key:
                t_target = None
                t_high = _topic_config(
                    prefix, device_id, cooling_key, _infer_field(msgs[cooling_key])
                )
                t_low = _topic_config(prefix, device_id, day_key, _infer_field(msgs[day_key]))
            elif day_key and night_key:
                t_target = None
                t_high = _topic_config(prefix, device_id, day_key, _infer_field(msgs[day_key]))
                t_low = _topic_config(prefix, device_id, night_key, _infer_field(msgs[night_key]))
            elif day_key:
                t_target = _topic_config(prefix, device_id, day_key, _infer_field(msgs[day_key]))
                t_high = None
                t_low = None
            else:
                t_target = None
                t_high = None
                t_low = None

            # Holiday & quick-veto topics: resolve first, fall back to canonical name.
            # Always created so write topics are available even before data arrives.
            h_start_key = _resolve_key(msgs, "zone_holiday_start", n=zone)
            h_start_field = _infer_field(msgs[h_start_key]) if h_start_key else "value.value"
            holiday_start = _topic_config(
                prefix,
                device_id,
                h_start_key or f"Z{zone}HolidayStartPeriod",
                h_start_field,
            )
            h_end_key = _resolve_key(msgs, "zone_holiday_end", n=zone)
            h_end_field = _infer_field(msgs[h_end_key]) if h_end_key else "value.value"
            holiday_end = _topic_config(
                prefix,
                device_id,
                h_end_key or f"Z{zone}HolidayEndPeriod",
                h_end_field,
            )
            h_start_time_key, h_start_time_field = _find_nested(
                msgs, "zone_holiday_start_time", n=zone
            )
            holiday_start_time = (
                _topic_config(
                    prefix, device_id, h_start_time_key, h_start_time_field, writable=False
                )
                if h_start_time_key
                else None
            )
            h_end_time_key, h_end_time_field = _find_nested(msgs, "zone_holiday_end_time", n=zone)
            holiday_end_time = (
                _topic_config(prefix, device_id, h_end_time_key, h_end_time_field, writable=False)
                if h_end_time_key
                else None
            )

            qv_temp_key = _resolve_key(msgs, "zone_quick_veto_temp", n=zone)
            qv_temp_field = _infer_field(msgs[qv_temp_key]) if qv_temp_key else "value.value"
            quick_veto_temp = _topic_config(
                prefix,
                device_id,
                qv_temp_key or f"Z{zone}QuickVetoTemp",
                qv_temp_field,
            )
            qv_dur_key = _resolve_key(msgs, "zone_quick_veto_duration", n=zone)
            qv_dur_field = _infer_field(msgs[qv_dur_key]) if qv_dur_key else "value.value"
            quick_veto_duration = _topic_config(
                prefix,
                device_id,
                qv_dur_key or f"Z{zone}QuickVetoDuration",
                qv_dur_field,
            )
            qv_ed_key = _resolve_key(msgs, "zone_quick_veto_end_date", n=zone)
            qv_ed_field = _infer_field(msgs[qv_ed_key]) if qv_ed_key else "value.value"
            quick_veto_end_date = _topic_config(
                prefix,
                device_id,
                qv_ed_key or f"Z{zone}QuickVetoEndDate",
                qv_ed_field,
            )
            qv_et_key = _resolve_key(msgs, "zone_quick_veto_end_time", n=zone)
            qv_et_field = _infer_field(msgs[qv_et_key]) if qv_et_key else "value.value"
            quick_veto_end_time = _topic_config(
                prefix,
                device_id,
                qv_et_key or f"Z{zone}QuickVetoEndTime",
                qv_et_field,
            )
            has_quick_veto = bool(qv_temp_key or qv_dur_key or qv_ed_key or qv_et_key)

            zs_key = _resolve_key(msgs, "zone_status", n=zone)
            zone_status_cfg = _topic_config(
                prefix,
                device_id,
                zs_key or f"Z{zone}Status",
                _infer_field(msgs[zs_key]) if zs_key else "value.value",
                writable=False,
            )
            sf_key = _resolve_key(msgs, "zone_sf_mode", n=zone)
            zone_sf_mode = (
                _topic_config(prefix, device_id, sf_key, _infer_field(msgs[sf_key]))
                if sf_key
                else None
            )
            effective_target = (
                _topic_config(
                    prefix, device_id, eff_key, _infer_field(msgs[eff_key]), writable=False
                )
                if eff_key
                else None
            )

            hc_status_key, hc_status_field = _find_nested(msgs, "hc_status", n=zone)
            hc_status_cfg = (
                _topic_config(prefix, device_id, hc_status_key, hc_status_field, writable=False)
                if hc_status_key
                else None
            )

            mode_cooling = (
                _topic_config(
                    prefix, device_id, cooling_mode_key, _infer_field(msgs[cooling_mode_key])
                )
                if cooling_mode_key
                else None
            )
            cooling_start_key = _resolve_key(msgs, "zone_cooling_start", n=zone)
            cooling_end_key = _resolve_key(msgs, "zone_cooling_end", n=zone)
            cooling_start = (
                _date_topic_config(prefix, device_id, cooling_start_key, msgs[cooling_start_key])
                if cooling_start_key
                else None
            )
            cooling_end = (
                _date_topic_config(prefix, device_id, cooling_end_key, msgs[cooling_end_key])
                if cooling_end_key
                else None
            )

            entities.append(
                DiscoveredClimate(
                    device_id=device_id,
                    key=f"{device_id}_zone{zone}",
                    name=f"{display_name} Zone {zone}",
                    mode=_topic_config(prefix, device_id, op_key, _infer_field(msgs[op_key])),
                    hvac_modes=hvac_modes,
                    current_temperature=current_temp,
                    target_temperature=t_target,
                    target_temperature_high=t_high,
                    target_temperature_low=t_low,
                    holiday_start=holiday_start,
                    holiday_end=holiday_end,
                    holiday_start_time=holiday_start_time,
                    holiday_end_time=holiday_end_time,
                    quick_veto_temp=quick_veto_temp,
                    quick_veto_duration=quick_veto_duration,
                    quick_veto_end_date=quick_veto_end_date,
                    quick_veto_end_time=quick_veto_end_time,
                    has_quick_veto=has_quick_veto,
                    zone=zone,
                    zone_status=zone_status_cfg,
                    has_zone_status=zs_key is not None,
                    effective_target=effective_target,
                    sf_mode=zone_sf_mode,
                    run_data_status=run_data_status_cfg,
                    compressor_state=compressor_state_cfg,
                    hc_status=hc_status_cfg,
                    mode_cooling=mode_cooling,
                    cooling_start=cooling_start,
                    cooling_end=cooling_end,
                    cooling=cooling,
                    mode_vocab=_vocab,
                    device_key=f"{device_id}_zone{zone}",
                    device_name=f"{display_name} Zone {zone}",
                    parent_key=prefix,
                    manufacturer=_manufacturer,
                    model=_model,
                    sw_version=_sw,
                    hw_version=_hw,
                )
            )

            # --- Zone room humidity (z1RoomHumidity is lower-case in older sets) ---
            hum_key = _resolve_key(msgs, "zone_room_humidity", n=zone)
            if hum_key:
                hum_field = _infer_field(msgs[hum_key])
                if _is_number(_get(msgs[hum_key], hum_field)):
                    entities.append(
                        DiscoveredSensor(
                            device_id=device_id,
                            key=f"{device_id}_zone{zone}_room_humidity",
                            name="Room Humidity",
                            topic=_topic_config(
                                prefix, device_id, hum_key, hum_field, writable=False
                            ),
                            device_class="humidity",
                            state_class="measurement",
                            unit="%",
                            unique_id_prefix="ebusd_zone",
                            device_key=f"{device_id}_zone{zone}",
                            device_name=f"{display_name} Zone {zone}",
                            parent_key=prefix,
                            manufacturer=_manufacturer,
                            model=_model,
                            sw_version=_sw,
                            hw_version=_hw,
                        )
                    )
            # Zone time program (Z{n}Timer_*), on the same Zone device.
            found = _discover_time_program(msgs, prefix, device_id, "zone", n=zone)
            if found is not None:
                tf_cfg, slot_cfgs = found
                entities.append(
                    DiscoveredTimeProgram(
                        device_id=device_id,
                        key=f"{device_id}_zone{zone}_timer",
                        name="Heating Time Program",
                        program="heating",
                        timeframes=tf_cfg,
                        slots=slot_cfgs,
                        has_temperature=True,
                        device_key=f"{device_id}_zone{zone}",
                        device_name=f"{display_name} Zone {zone}",
                        parent_key=prefix,
                        manufacturer=_manufacturer,
                        model=_model,
                        sw_version=_sw,
                        hw_version=_hw,
                    )
                )

        # --- Auto-discovered sensors (pressure, energy, power, COP) ---
        _dev_label = DEVICE_TYPE_LABELS.get(device_id.lower(), device_id.upper())
        _heat_pump_key = device_id
        _heat_pump_name = f"{display_name} {_dev_label}"
        _own_sensors = any(device_id.lower() in (c.circuits or ()) for c in _SENSOR_CONFIGS)
        for pattern in _SENSOR_CONFIGS:
            if (
                device_id.lower() not in (pattern.circuits or ())
                if _own_sensors
                else pattern.circuits is not None
            ):
                continue
            found_key, found_field = _find_topic(msgs, list(pattern.topic_keys))
            if found_key is None:
                continue
            if pattern.field is not None:
                # Sub-field of a message with several fields: only once it has a value.
                found_field = f"{pattern.field}.value"
                if _get(msgs[found_key], found_field) is None:
                    continue
            if pattern.numeric_only and not _is_number(_get(msgs[found_key], found_field)):
                continue

            key_suffix = pattern.key or pattern.topic_keys[0].lower()

            # Only one outside-temperature entity, even if several devices publish it.
            if key_suffix == "outside_temperature":
                if _outdoor_found:
                    continue
                _outdoor_found = True

            # Route DHW-tagged sensors onto the Hot Water device when available.
            if pattern.device_role == "hwc" and _hwc_owner is not None:
                _s_dev_key = f"{_hwc_owner}_hwc"
                _s_dev_name = f"{display_name} Hot Water"
            else:
                _s_dev_key = _heat_pump_key
                _s_dev_name = _heat_pump_name

            entities.append(
                DiscoveredSensor(
                    device_id=device_id,
                    key=f"{device_id}_{key_suffix}",
                    name=pattern.name,
                    topic=_topic_config(prefix, device_id, found_key, found_field, writable=False),
                    device_class=pattern.device_class,
                    state_class=pattern.state_class,
                    unit=pattern.unit,
                    unique_id_prefix=pattern.unique_id_prefix,
                    kind=pattern.kind,
                    options=pattern.options,
                    entity_category=pattern.entity_category,
                    enabled_default=pattern.enabled_default,
                    poll_priority=pattern.poll_priority,
                    translation_key=pattern.translation_key,
                    device_key=_s_dev_key,
                    device_name=_s_dev_name,
                    parent_key=prefix,
                    manufacturer=_manufacturer,
                    model=_model,
                    sw_version=_sw,
                    hw_version=_hw,
                )
            )

    # Hot water cylinder loading, on the Hot Water device of a heat pump system.
    if _hwc_owner is not None and (run_data_status_cfg or compressor_state_cfg):
        _hwc_meta = discover_device_meta(by_device, _hwc_owner)
        entities.append(
            DiscoveredHwcLoading(
                device_id=_hwc_owner,
                key=f"{_hwc_owner}_hwc_loading",
                name="Cylinder Loading",
                run_data_status=run_data_status_cfg,
                compressor_state=compressor_state_cfg,
                device_key=f"{_hwc_owner}_hwc",
                device_name=f"{display_name} Hot Water",
                parent_key=prefix,
                manufacturer=_mf or "",
                model=_hwc_meta.get("model", ""),
                sw_version=_hwc_meta.get("sw_version", ""),
                hw_version=_hwc_meta.get("hw_version", ""),
            )
        )

    # Outside temperature may only be available as the passive eBUS broadcast.
    if not _outdoor_found:
        for _dev, _msgs in by_device.items():
            if _dev.lower() != "broadcast":
                continue
            _key = next((k for k in _msgs if k.lower() == "outsidetemp"), None)
            if _key is None:
                continue
            entities.append(
                DiscoveredSensor(
                    device_id=_dev,
                    key=f"{prefix}_outside_temperature",
                    name="Outside Temperature",
                    topic=_topic_config(
                        prefix, _dev, _key, _infer_field(_msgs[_key]), writable=False
                    ),
                    device_class="temperature",
                    state_class="measurement",
                    unit="°C",
                    unique_id_prefix="ebusd_outdoor",
                    device_key=prefix,
                    device_name=display_name,
                    parent_key=prefix,
                    manufacturer=_mf or "",
                )
            )
            break

    return entities
