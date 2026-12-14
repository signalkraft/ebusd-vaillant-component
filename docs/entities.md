---
hide:
  - toc
---

# Entities

Entities provided by the ebusd Vaillant integration.

| Entity Name | Description | Type | Supported Features |
|---|---|---|---|
| `EbusdClimateEntity` | Climate entity for a heating zone: target temperature, HVAC mode, and boost/away presets. | `climate` | `TURN_ON, TURN_OFF, PRESET_MODE, TARGET_TEMPERATURE, TARGET_TEMPERATURE_RANGE` |
| `_EbusdSetpointBase` | Shared base for simple setpoint-only climate entities (no modes or presets). | `climate` | `--` |
| `EbusdWaterHeaterEntity` | Water heater for a hot water circuit: temperature, operation mode, away mode, and on/off. | `water_heater` | `TARGET_TEMPERATURE, OPERATION_MODE, ON_OFF, AWAY_MODE` |
| `EbusdSensor` | Numeric sensor: temperatures, pressure, power, energy, COP, compressor and pump values, counters. | `sensor` | `--` |
| `EbusdEnumSensor` | Text sensor for an ebusd value list: heat pump status and compressor state. | `sensor` | `--` |
| `EbusdHwcLoadingSensor` | Running sensor on the Hot Water device: on while the heat pump loads the hot water cylinder. | `binary_sensor` | `--` |
| `EbusdFaultSensor` | Problem sensor that is on while a device reports a current error; the codes are in the `errors` attribute. | `binary_sensor` | `--` |
| `EbusdTimeProgramSensor` | Read-only weekly time program (schedule) of a zone, hot water or circulation. | `sensor` | `--` |
| `EbusdAwayModeSwitch` | Switch to toggle away mode (holiday) for a heating zone, setting start/end dates on ebusd. | `switch` | `--` |
| `EbusdHwcAwayModeSwitch` | Switch to toggle away mode (holiday) for a hot water circuit, setting dates on ebusd. | `switch` | `--` |
| `EbusdHwcBoostSwitch` | Switch to toggle hot water boost mode (load) on a water heater circuit. | `switch` | `--` |
| `EbusdQuickVetoSwitch` | Switch to activate/cancel quick veto (boost) for a heating zone. | `switch` | `--` |
| `EbusdQuickVetoEndEntity` | Datetime entity showing when the quick veto expires on a heating zone. | `datetime` | `--` |
| `EbusdHolidayEntity` | Datetime entity for holiday start/end dates on a heating zone or hot water circuit. | `datetime` | `--` |
| `EbusdCoolingDateEntity` | Date entity for the cooling season start/end (`CoolingStartDate` / `CoolingEndDate`). | `datetime` | `--` |

## Auto-discovered sensors

The integration also creates sensors when the corresponding ebusd topic is
present. Temperatures, humidity, pressure, power and energy sensors use the
matching Home Assistant device class and are grouped on the device that
publishes them.

| Sensor | MQTT topic | Unit |
|---|---|---|
| Outside Temperature | `DisplayedOutsideTemp` (fallback `OutsideTemp`) | °C |
| Outside Temperature Average | `OutsideTempAvg` | °C |
| Room Humidity | `Z{n}RoomHumidity` / `z{n}RoomHumidity` | % |
| Maximum Room Humidity | `MaxRoomHumidity` | % |
| Room Temperature / Room Humidity (controller's own sensor) | `RoomTemp` / `RoomHumidity` | °C / % |
| Remote *n* Room Temperature / Humidity (VR 92 at address *n*, 1-7) | `VR92Addr{n}RoomTemp` / `VR92Addr{n}RoomHumidity` | °C / % |
| Green iQ (`on` / `off`, read-only) | `GreenIQ` | -- |
| Water Pressure | `WaterPressure` / `DisplaySystemPressure` | bar |
| Electrical power, energy and COP | `PowerConsumptionHmu`, `Yield*`, `Cop*`, ... | kW / kWh / -- |

## Heat pump sensors

Created on the heat pump device when ebusd answers for the message. Which
messages exist depends on the heat pump: the aroTHERM plus, for example, has no
`RunDataFlowTemp`, so flow and return temperature come from `Status01`.

| Sensor | MQTT topic | Unit | Default |
|---|---|---|---|
| Heat Pump Status | `RunDataStatuscode` | -- (enum) | enabled |
| Compressor State | `Status01` field `pumpstate` (`off`, `on` = heating, `overrun`, `hwc` = hot water) | -- (enum) | enabled |
| Flow Temperature | `Status01` field `temp` | °C | enabled |
| Return Temperature | `Status01` field `temp_1` | °C | enabled |
| Compressor Speed | `RunDataCompressorSpeed` | Hz (revolutions per second) | enabled |
| Compressor Modulation | `CurrentCompressorUtil` | % | enabled |
| Air Inlet Temperature | `RunDataAirInletTemp` | °C | enabled |
| Building Circuit Pump Power | `RunDataBuildingCPumpPower` | % | enabled |
| Building Circuit Flow | `BuildingCircuitFlow` | L/h | enabled |
| Compressor Hours / Starts | `RunStatsCompressorHours` / `RunStatsCompressorStarts` | h / -- | enabled, diagnostic |
| Operating hours (total, heating, hot water), building circuit pump, fan and 4-port valve hours and starts | `RunStatsHMUHours`, `RunStatsHcHours`, `RunStatsHwcHours`, `RunStatsBuildingPumpHours`, `RunStatsBuildingCPumpStarts`, `RunStatsFan1Hours`, `RunStatsFan1Starts`, `RunStats4PortValveHours`, `RunStats4PortValveSwitches` | h / -- | disabled, diagnostic |
| Compressor inlet/outlet temperature, expansion valve outlet temperature, high pressure, fan speed, expansion valve position, energy integral, compressor block time | `RunDataCompressorInletTemp`, `RunDataCompressorOutletTemp`, `RunDataEEVOutletTemp`, `RunDataHighPressure`, `RunDataFan1Speed`, `RunDataEEVPositionAbs`, `EnergyIntegral`, `CompressorBlocktime` | °C / bar / rpm / -- / °min / min | disabled, diagnostic |

Disabled sensors are not polled. Once you enable one, the integration asks
ebusd to poll its message.

## Solar station

A PMS02 / VPM-S solar station (ebusd circuit `pms`, definition `06.pms`) gets
its own **Solar** device. ebusd reads it on its own eBUS or the system bus.

| Sensor | MQTT topic | Unit |
|---|---|---|
| Collector Flow Temperature | `Ntc1Sensor` | °C |
| Collector Return Temperature | `Ntc2Sensor` | °C |
| Buffer Flow Temperature | `Ntc3Sensor` | °C |
| Buffer Return Temperature | `Ntc4Sensor` | °C |
| Solar Pump Power | `SolPumpPower` | % |
| Solar Pump (`on` / `off`) | `SolPumpRelay` | -- |
| Solar Loading Mode (1 hot water support, 2 heating support, 3 +10 K, 4 swimming pool, 5-7 the same with external control) | `CurrentVPMLoadingMode` | -- |
| Solar Yield Today / Total | `YieldCurrentDay` / `YieldTotal` | kWh |

## Fault binary sensors

A **Fault** binary sensor (device class `problem`) is created for every device
that publishes `Currenterror` (heat pump and system controller). It is on while
at least one of the five error slots is set; the attribute `errors` lists the
codes.

## Heat pump activity

On heat pump systems the integration combines two messages of the heat pump to
show what it is doing:

* `Status01` field `pumpstate`: the compressor state (`on` = heating, `hwc` =
  loading the hot water cylinder). The system controller reads it every few
  seconds, so it is current.
* `RunDataStatuscode`: the detailed status. It is polled and can be a few
  minutes old, but tells heating from cooling and covers the backup heater.

They are used by:

| Entity | What it shows |
|---|---|
| Climate (zones) | `hvac_action` heating while the compressor heats or the backup heater runs for heating, cooling from the status code, idle while the heat pump loads hot water or is off |
| Water heater | Attribute `heating`: true while the heat pump loads the cylinder (compressor or backup heater) |
| **Cylinder Loading** (binary sensor, device class `running`, Hot Water device) | Same as the water heater's `heating` attribute, with its own history |

Without `Status01` (e.g. other heat pump models), the status code alone
decides. On boiler systems (`bai`), `pumpstate` is the heating pump and is not
used.
