# ebusd Vaillant

[![Build & Test](https://github.com/signalkraft/ebusd-vaillant-component/actions/workflows/build-test.yaml/badge.svg)](https://github.com/signalkraft/ebusd-vaillant-component/actions/workflows/build-test.yaml)

Home Assistant custom component for Vaillant heating and hot water systems
controlled over [ebusd](https://github.com/john30/ebusd) via MQTT.

[Read the full documentation](https://signalkraft.com/ebusd-vaillant-component/).

## Features

- **Auto-discovery**  -  no manual entity configuration; entities appear as ebusd publishes topics
- **Heating zones (Z1-Z4)**  -  HVAC mode, temperature control, holiday schedules, quick veto (boost)
- **Hot water (HWC)**  -  operation mode, target/current temperature
- **Water pressure sensor**  -  live pressure reading in bar
- **Preset modes**  -  Boost (quick veto) and Away (holiday period)
- **Time programs**  -  weekly schedules of heating zones, hot water and circulation as sensors (state, full schedule, next change)
- **Time program editor**  -  edit schedules with standard HA controls: pick a weekday, then set the slot count and each slot's start/end time (and target temperature for heating zones). Times snap to the controller's 10-minute steps. Edits are collected and sent to the controller, 10 seconds after the last change

## Requirements

![](docs/assets/ebus-hardware.svg)

- eBUS hardware adapter, such as the [C6 stick](https://adapter.ebusd.eu/v5-c6/stick.en.html)
- An [ebusd](https://github.com/john30/ebusd) instance publishing Vaillant messages to MQTT, see [ebus setup](https://signalkraft.com/ebusd-vaillant-component/ebusd/)
- Home Assistant with the [MQTT integration](https://www.home-assistant.io/integrations/mqtt/) configured

## Installation (Marketplace)

[![Open in the Home Assistant Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=signalkraft&repository=ebusd-vaillant-component&category=integration)

1. Go to **Settings → Marketplace** (Home Assistant 2026.11+) or **HACS** (older versions)
   and search for `ebusd Vaillant`, or use the button above
2. Click **Install**, restart Home Assistant if prompted
3. Add the integration through
   **Settings → Devices & services → Add integration
   → ebusd Vaillant**
   ([or click here](https://my.home-assistant.io/redirect/config_flow_start/?domain=ebusd_vaillant))
4. Configure the MQTT topic prefix (default: `ebusd`) and display name

## Installation (manual)

1. Download the latest `ebusd_vaillant.zip` from the
   [releases page](https://github.com/signalkraft/ebusd-vaillant-component/releases)
2. Unzip into your Home Assistant `custom_components` directory so the path
   becomes `custom_components/ebusd_vaillant/`
3. Restart Home Assistant
4. Add the integration through
   **Settings → Devices & services → Add integration
   → ebusd Vaillant**
   ([or click here](https://my.home-assistant.io/redirect/config_flow_start/?domain=ebusd_vaillant))
5. Configure the MQTT topic prefix (default: `ebusd`) and display name

> **Note:** Entities are discovered as ebusd publishes their topics. After adding the integration, it can take a few minutes for all entities to appear in Home Assistant.

## Configuration

| Setting     | Default    | Description                   |
|-------------|------------|-------------------------------|
| MQTT prefix | `ebusd`    | Root topic ebusd publishes to |
| Name        | `Vaillant` | Label prefix for entity names |

## Services

For automations: `set_quick_veto`, `cancel_quick_veto`, `set_away`, `cancel_away`,
`hot_water_boost`, `set_cooling_for_days` and `cancel_cooling_for_days`, see
[Services](https://signalkraft.com/ebusd-vaillant-component/services/).

For troubleshooting:

- `ebusd_vaillant.dump_mqtt_values`  -  returns all accumulated MQTT values as YAML
- `ebusd_vaillant.record_topic_changes`  -  listens for `timeout` seconds and returns received topic values

When you report an issue, attach the diagnostics download: **Settings > Devices &
services > ebusd Vaillant**, three-dot menu, **Download diagnostics**. It holds the cached ebusd values
and what the integration discovered from them; device serial numbers are removed.

## MQTT Mapping

See the [MQTT Mapping](https://signalkraft.com/ebusd-vaillant-component/mapping/) page for the complete reference of which topics map to which Home Assistant controls.

## Troubleshooting

Check the [ebus setup & troubleshooting](https://signalkraft.com/ebusd-vaillant-component/ebusd/#troubleshooting) guide.

## Forks

Releases ship `ebusd_vaillant.zip` (`"zip_release": true` in `hacs.json`), so the
Home Assistant marketplace can count downloads. A fork without that release
asset can't be installed through HACS: set `"zip_release": false` and remove
`"filename"` in your fork's `hacs.json`, and HACS installs from the repository
instead.
