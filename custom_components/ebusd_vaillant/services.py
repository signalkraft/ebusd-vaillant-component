"""Entity services for ebusd Vaillant: cooling season, quick veto, away and hot water boost."""

from __future__ import annotations

import inspect
from typing import Any

import voluptuous as vol
from homeassistant.const import ATTR_ENTITY_ID, ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_extract_entity_ids

from .const import DOMAIN

SERVICE_SET_COOLING_FOR_DAYS = "set_cooling_for_days"
SERVICE_CANCEL_COOLING_FOR_DAYS = "cancel_cooling_for_days"
SERVICE_SET_QUICK_VETO = "set_quick_veto"
SERVICE_CANCEL_QUICK_VETO = "cancel_quick_veto"
SERVICE_SET_AWAY = "set_away"
SERVICE_CANCEL_AWAY = "cancel_away"
SERVICE_HOT_WATER_BOOST = "hot_water_boost"
ATTR_DURATION_DAYS = "duration_days"
ATTR_DURATION_HOURS = "duration_hours"
ATTR_START_DATE = "start_date"
ATTR_END_DATE = "end_date"
ATTR_ENABLE = "enable"

_ENTITIES_KEY = f"{DOMAIN}_service_entities"

# Home Assistant 2026.12 dropped the leading hass argument (it is taken from the call).
_EXTRACT_TAKES_HASS = "hass" in inspect.signature(async_extract_entity_ids).parameters

# service -> entity method; entities without the method do not support the service
_METHODS = {
    SERVICE_SET_COOLING_FOR_DAYS: "async_set_cooling_for_days",
    SERVICE_CANCEL_COOLING_FOR_DAYS: "async_cancel_cooling_for_days",
    SERVICE_SET_QUICK_VETO: "async_set_quick_veto",
    SERVICE_CANCEL_QUICK_VETO: "async_cancel_quick_veto",
    SERVICE_SET_AWAY: "async_set_away",
    SERVICE_CANCEL_AWAY: "async_cancel_away",
    SERVICE_HOT_WATER_BOOST: "async_hot_water_boost",
}


def _check_dates(data: dict[str, Any]) -> dict[str, Any]:
    if data[ATTR_END_DATE] < data[ATTR_START_DATE]:
        raise vol.Invalid("end_date must not be before start_date")
    return data


_SCHEMAS = {
    SERVICE_SET_COOLING_FOR_DAYS: cv.make_entity_service_schema(
        {vol.Required(ATTR_DURATION_DAYS): vol.All(vol.Coerce(int), vol.Range(min=1, max=365))}
    ),
    SERVICE_CANCEL_COOLING_FOR_DAYS: cv.make_entity_service_schema({}),
    SERVICE_SET_QUICK_VETO: cv.make_entity_service_schema(
        {
            vol.Required(ATTR_TEMPERATURE): vol.All(vol.Coerce(float), vol.Range(min=5, max=30)),
            vol.Optional(ATTR_DURATION_HOURS): vol.All(
                vol.Coerce(float), vol.Range(min=0.5, max=12)
            ),
        }
    ),
    SERVICE_CANCEL_QUICK_VETO: cv.make_entity_service_schema({}),
    SERVICE_SET_AWAY: vol.All(
        cv.make_entity_service_schema(
            {vol.Required(ATTR_START_DATE): cv.date, vol.Required(ATTR_END_DATE): cv.date}
        ),
        _check_dates,
    ),
    SERVICE_CANCEL_AWAY: cv.make_entity_service_schema({}),
    SERVICE_HOT_WATER_BOOST: cv.make_entity_service_schema(
        {vol.Optional(ATTR_ENABLE, default=True): cv.boolean}
    ),
}


@callback
def register_entity(hass: HomeAssistant, entity: Any) -> None:
    """Make a climate or water heater entity reachable by the services."""
    hass.data.setdefault(_ENTITIES_KEY, set()).add(entity)


@callback
def unregister_entity(hass: HomeAssistant, entity: Any) -> None:
    hass.data.get(_ENTITIES_KEY, set()).discard(entity)


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the services once per HA instance."""
    if hass.services.has_service(DOMAIN, SERVICE_SET_COOLING_FOR_DAYS):
        return

    async def _handle(call: ServiceCall) -> None:
        method = _METHODS[call.service]
        entities = {e.entity_id: e for e in hass.data.get(_ENTITIES_KEY, set())}
        # Entities named explicitly must support the service; entities pulled in by an
        # area, device or label target are skipped when they don't.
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
