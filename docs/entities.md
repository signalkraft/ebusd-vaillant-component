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
| `_EbusdNumericSensor` | Base class: subscribes to one MQTT topic and exposes a float value. | `sensor` | `--` |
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
| Water Pressure | `WaterPressure` / `DisplaySystemPressure` | bar |
| Electrical power, energy and COP | `PowerConsumptionHmu`, `Yield*`, `Cop*`, ... | kW / kWh / -- |
