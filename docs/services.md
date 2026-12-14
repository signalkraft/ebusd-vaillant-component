---
hide:
  - toc
---

# Services

Home Assistant services available via the ebusd Vaillant integration.

## Integration Services

These services are provided by the integration itself and are not tied to a specific entity.

| Service | Description | Fields |
|---|---|---|
| [`dump_mqtt_values`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.dump_mqtt_values) | Returns all ebusd MQTT values accumulated since startup as a YAML dict, keyed by device. Also creates a persistent notification with the output. | -- |
| [`record_topic_changes`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.record_topic_changes) | Subscribes to the configured ebusd MQTT prefix for a configurable duration and returns all received messages as a list of {ts, topic, value} entries. | `timeout` (number, optional, default: 10) |

## Climate

Available on: `EbusdClimateEntity`, `_EbusdSetpointBase`

| Service | Description | Extra Fields |
|---|---|---|
| [`set_temperature`](https://my.home-assistant.io/redirect/developer_call_service/?service=climate.set_temperature) | Set target temperature. | `temperature` (float), `preset_mode` (str, optional) |
| [`set_preset_mode`](https://my.home-assistant.io/redirect/developer_call_service/?service=climate.set_preset_mode) | Set preset mode. | `preset_mode` (str) |
| [`turn_on`](https://my.home-assistant.io/redirect/developer_call_service/?service=climate.turn_on) | Turn the climate entity on. | -- |
| [`turn_off`](https://my.home-assistant.io/redirect/developer_call_service/?service=climate.turn_off) | Turn the climate entity off. | -- |
| [`ebusd_vaillant.set_cooling_for_days`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.set_cooling_for_days) | Start the controller's manual cooling season window. | `duration_days` (int, 1-365) |
| [`ebusd_vaillant.cancel_cooling_for_days`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.cancel_cooling_for_days) | Cancel the cooling season window and turn cooling off. | -- |
| [`ebusd_vaillant.set_quick_veto`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.set_quick_veto) | Heat the zone to a temperature for some hours (quick veto). | `temperature` (float, 5-30), `duration_hours` (float, 0.5-12, optional, default: option) |
| [`ebusd_vaillant.cancel_quick_veto`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.cancel_quick_veto) | End a running quick veto. | -- |
| [`ebusd_vaillant.set_away`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.set_away) | Set the holiday period. | `start_date` (date), `end_date` (date) |
| [`ebusd_vaillant.cancel_away`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.cancel_away) | Clear the holiday period. | -- |

## Water Heater

Available on: `EbusdWaterHeaterEntity`

| Service | Description | Extra Fields |
|---|---|---|
| [`set_temperature`](https://my.home-assistant.io/redirect/developer_call_service/?service=water_heater.set_temperature) | Set target temperature. | `temperature` (float) |
| [`set_operation_mode`](https://my.home-assistant.io/redirect/developer_call_service/?service=water_heater.set_operation_mode) | Set operation mode. | `operation_mode` (str) |
| [`turn_on`](https://my.home-assistant.io/redirect/developer_call_service/?service=water_heater.turn_on) | Turn the water heater on. | -- |
| [`turn_off`](https://my.home-assistant.io/redirect/developer_call_service/?service=water_heater.turn_off) | Turn the water heater off. | -- |
| [`turn_away_mode_on`](https://my.home-assistant.io/redirect/developer_call_service/?service=water_heater.turn_away_mode_on) | Turn away mode on. | -- |
| [`turn_away_mode_off`](https://my.home-assistant.io/redirect/developer_call_service/?service=water_heater.turn_away_mode_off) | Turn away mode off. | -- |
| [`ebusd_vaillant.set_away`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.set_away) | Set the holiday period of the hot water. | `start_date` (date), `end_date` (date) |
| [`ebusd_vaillant.cancel_away`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.cancel_away) | Clear the holiday period of the hot water. | -- |
| [`ebusd_vaillant.hot_water_boost`](https://my.home-assistant.io/redirect/developer_call_service/?service=ebusd_vaillant.hot_water_boost) | Load the cylinder once now, or stop the boost. | `enable` (bool, optional, default: true) |

## Switch

Available on: `EbusdAwayModeSwitch`, `EbusdHwcAwayModeSwitch`, `EbusdHwcBoostSwitch`, `EbusdQuickVetoSwitch`

| Service | Description | Extra Fields |
|---|---|---|
| [`turn_on`](https://my.home-assistant.io/redirect/developer_call_service/?service=switch.turn_on) | Turn the switch on. | -- |
| [`turn_off`](https://my.home-assistant.io/redirect/developer_call_service/?service=switch.turn_off) | Turn the switch off. | -- |

## Datetime

Available on: `EbusdQuickVetoEndEntity`, `EbusdHolidayEntity`

| Service | Description | Extra Fields |
|---|---|---|
| [`set_value`](https://my.home-assistant.io/redirect/developer_call_service/?service=datetime.set_value) | Set the date/time value. | `datetime` (datetime), `date` (date, optional), `time` (time, optional) |
