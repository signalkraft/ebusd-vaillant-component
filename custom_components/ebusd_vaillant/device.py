"""Helper to build DeviceInfo for ebusd Vaillant entities."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DEFAULT_AREA, DEFAULT_MANUFACTURER, DOMAIN

# MQTT prefix -> device registry ID of the system (parent) device.
# Populated in async_setup_entry before the platforms are forwarded.
PARENT_DEVICE_IDS: dict[str, str] = {}

# Home Assistant added DeviceInfo(via_device_id=...) after 2026.5; older
# versions only understand via_device=(domain, identifier).
_SUPPORTS_VIA_DEVICE_ID = "via_device_id" in DeviceInfo.__annotations__


def _device_info_fields(config) -> dict:
    """Return the DeviceInfo fields for *config*, grouping it under the correct HA device.

    All sub-devices (zones, circuits, hot water) point at the parent system
    device (identified by the MQTT prefix) via ``via_device_id``.  The parent
    device is created in ``async_setup_entry`` before any platform is set up,
    so its registry ID is always known here.  Older Home Assistant versions
    fall back to the deprecated identifier tuple.
    """
    fields: dict = {
        "identifiers": {(DOMAIN, config.device_key)},
        "name": config.device_name,
        "manufacturer": config.manufacturer or DEFAULT_MANUFACTURER,
        "suggested_area": DEFAULT_AREA,
    }
    if config.model:
        fields["model"] = config.model
    if config.sw_version:
        fields["sw_version"] = config.sw_version
    if config.hw_version:
        fields["hw_version"] = config.hw_version
    if config.device_key != config.parent_key:
        parent_id = PARENT_DEVICE_IDS.get(config.parent_key)
        if _SUPPORTS_VIA_DEVICE_ID and parent_id:
            fields["via_device_id"] = parent_id
        else:
            fields["via_device"] = (DOMAIN, config.parent_key)
    return fields


def build_device_info(config) -> DeviceInfo:
    """Return a DeviceInfo for *config*, grouping it under the correct HA device."""
    # DeviceInfo is a TypedDict before Home Assistant 2026.12 and a dataclass
    # afterwards; building it from keyword arguments works for both.
    return DeviceInfo(**_device_info_fields(config))


def move_time_program_entities(hass: HomeAssistant, entry: ConfigEntry, config) -> None:
    """Re-attach all entities of a time program to the device it is now assigned to.

    The Hot Water / Circulation programs are placed on the Hot Water device once
    it is known.  If an earlier discovery pass created them on the Controller
    (the water heater was not discovered yet), this moves them over.
    """
    ent_reg = er.async_get(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, **_device_info_fields(config)
    )
    prefixes = (f"ebusd_time_program_{config.key}", f"ebusd_tp_edit_{config.key}_")
    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if ent.unique_id.startswith(prefixes) and ent.device_id != device.id:
            ent_reg.async_update_entity(ent.entity_id, device_id=device.id)
