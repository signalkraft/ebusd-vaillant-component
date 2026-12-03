"""Entity services for ebusd Vaillant (cooling season)."""

from __future__ import annotations

import inspect
from typing import Any

import voluptuous as vol
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_extract_entity_ids

from .const import DOMAIN

SERVICE_SET_COOLING_FOR_DAYS = "set_cooling_for_days"
SERVICE_CANCEL_COOLING_FOR_DAYS = "cancel_cooling_for_days"
ATTR_DURATION_DAYS = "duration_days"

_ENTITIES_KEY = f"{DOMAIN}_cooling_entities"

# Home Assistant 2026.12 dropped the leading hass argument (it is taken from the call).
_EXTRACT_TAKES_HASS = "hass" in inspect.signature(async_extract_entity_ids).parameters

_METHODS = {
    SERVICE_SET_COOLING_FOR_DAYS: "async_set_cooling_for_days",
    SERVICE_CANCEL_COOLING_FOR_DAYS: "async_cancel_cooling_for_days",
}

_SCHEMAS = {
    SERVICE_SET_COOLING_FOR_DAYS: cv.make_entity_service_schema(
        {vol.Required(ATTR_DURATION_DAYS): vol.All(vol.Coerce(int), vol.Range(min=1, max=365))}
    ),
    SERVICE_CANCEL_COOLING_FOR_DAYS: cv.make_entity_service_schema({}),
}


@callback
def register_climate_entity(hass: HomeAssistant, entity: Any) -> None:
    """Make a climate entity reachable by the cooling services."""
    hass.data.setdefault(_ENTITIES_KEY, set()).add(entity)


@callback
def unregister_climate_entity(hass: HomeAssistant, entity: Any) -> None:
    hass.data.get(_ENTITIES_KEY, set()).discard(entity)


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the cooling services once per HA instance."""
    if hass.services.has_service(DOMAIN, SERVICE_SET_COOLING_FOR_DAYS):
        return

    async def _handle(call: ServiceCall) -> None:
        method = _METHODS[call.service]
        entities = {e.entity_id: e for e in hass.data.get(_ENTITIES_KEY, set())}
        explicit = set(cv.ensure_list(call.data.get(ATTR_ENTITY_ID) or []))
        targets = []
        if _EXTRACT_TAKES_HASS:
            entity_ids = await async_extract_entity_ids(hass, call)  # type: ignore[call-arg,arg-type]
        else:
            entity_ids = await async_extract_entity_ids(call)
        for entity_id in sorted(entity_ids):
            entity = entities.get(entity_id)
            if entity is not None and hasattr(entity, method):
                targets.append(entity)
            elif entity_id in explicit:
                raise ServiceValidationError(f"{entity_id} does not support {call.service}")
        if not targets:
            raise ServiceValidationError(f"No entity supports {call.service}")
        data = {k: v for k, v in call.data.items() if k not in cv.ENTITY_SERVICE_FIELDS}
        for entity in targets:
            await getattr(entity, method)(**data)

    for service, schema in _SCHEMAS.items():
        hass.services.async_register(DOMAIN, service, _handle, schema=schema)


@callback
def async_unregister_services(hass: HomeAssistant) -> None:
    for service in _SCHEMAS:
        hass.services.async_remove(DOMAIN, service)
    hass.data.pop(_ENTITIES_KEY, None)
