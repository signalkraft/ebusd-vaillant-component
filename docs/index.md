# Getting Started

This Home Assistant component connects to an ebusd instance through MQTT and auto-discovers
Vaillant-compatible entities as topics appear. No manual configuration of individual entities is required.

## Installation

Before installing, make sure you have these prerequisites:

- **ebusd** configured to publish Vaillant messages over MQTT, see [my quick install guide](ebusd.md) or [read the full offical guide](https://adapter.ebusd.eu/v5-c6/steps.en.html)
- **Home Assistant** with MQTT integration configured
- You know which topic ebusd is publishing MQTT messages on (`EBUSD_MQTTTOPIC`)

[Hardware Setup Guide](ebusd.md){ .md-button }

=== "Marketplace"

    [![Open in the Home Assistant Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=signalkraft&repository=ebusd-vaillant-component&category=integration)

    1. Go to **Settings :material-arrow-right: Marketplace** and search for `ebusd Vaillant`, or use the button above
    2. Click **Install**, restart Home Assistant if prompted
    3. Add the integration through
       **Settings :material-arrow-right: Devices & services :material-arrow-right: Add integration
       :material-arrow-right: ebusd Vaillant**
       ([or click here](https://my.home-assistant.io/redirect/config_flow_start/?domain=ebusd_vaillant))
    4. Configure the MQTT topic prefix (default: `ebusd`) and display name

    !!! note "Home Assistant before 2026.11"

        Older versions don't have the Marketplace. Search for `ebusd Vaillant` in **HACS** instead,
        the button above opens it there as well.

=== "Manual"

    1. Download the latest `ebusd_vaillant.zip` from the
       [releases page](https://github.com/signalkraft/ebusd-vaillant-component/releases)
    2. Unzip into your Home Assistant `custom_components` directory so the path
       becomes `custom_components/ebusd_vaillant/`
    3. Restart Home Assistant
    4. Add the integration through
       **Settings :material-arrow-right: Devices & services :material-arrow-right: Add integration
       :material-arrow-right: ebusd Vaillant**
       ([or click here](https://my.home-assistant.io/redirect/config_flow_start/?domain=ebusd_vaillant))
    5. Configure the MQTT topic prefix (default: `ebusd`) and display name

!!! info "Initial Startup"

    The component auto-discovers zones, water heater, and sensors on startup by sending discovery messages
    to ebusd for common device types. It may take a few minutes for all entities to be fully discovered.

## Comparison

|                   | ebusd-vaillant-component                                                         | [ebusd over MQTT](https://github.com/john30/ebusd/wiki/MQTT-integration)  | [mypyllant-component](https://github.com/signalkraft/mypyllant-component) |
|-------------------|----------------------------------------------------------------------------------|---------------------------------------------------------------------------|---------------------------------------------------------------------------|
| **Scope**         | Maps eBUS MQTT values to climate controls, partially replicates myVAILLANT app   | Direct mapping from eBUS data to HA entities                              | Matches myVAILLANT app structure & data availability                      |
| **Communication** | Local MQTT<br />Offline capable                                                  | Local MQTT<br />Offline capable                                           | Cloud API<br />No offline access                                          |
| **Requirements**  | eBUS adapter, ebusd, MQTT broker                                                 | eBUS adapter, ebusd, MQTT broker                                          | sensoNET / myVAILLANT gateway, myVAILLANT account                         |
| **Brands**        | Only tested on Vaillant                                                          | Any eBUS brand                                                            | Vaillant and some sub-brands                                              |
| **Limitations**   | Shows far less entities than ebusd over MQTT, but users can use both in parallel | Needs custom climate / hot water configuration to get functional controls | Relies on a somewhat temperamental cloud API, exposes less technical data |

## Tested Installation Types

* Vaillant aroTHERM plus heatpump & sensoCOMFORT VRC 720
* Have a different one? Check [data capture](data-capture.md) on how to create test data and get you rsystem supported

### MQTT

See the [MQTT Mapping](mapping.md) page for a complete reference of which topics
map to which Home Assistant controls.

## Development

See [Development](development.md) for instructions on setting up a local test environment, pre-commit hooks, and running tests.
