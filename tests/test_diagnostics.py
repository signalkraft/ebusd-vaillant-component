"""Diagnostics download."""

import json

from custom_components.ebusd_vaillant.diagnostics import async_get_config_entry_diagnostics
from tests.test_services import setup_entry  # noqa: F401
from tests.test_zone_status import OLD, _fire


async def test_diagnostics(hass, setup_entry):  # noqa: F811
    await _fire(hass, OLD)
    serial = {"value": {"prefix": 21, "product": "0020328845", "counter": "023345"}}
    await _fire(hass, {"Id": serial}, device="Scan.15")
    diag = await async_get_config_entry_diagnostics(hass, setup_entry)
    json.dumps(diag)  # must be serialisable
    assert diag["entry"]["data"] == {"mqtt_prefix": "ebusd"}
    assert diag["mqtt_values"]["ctlv2"]["Z1DayTemp"] == {"value": {"value": 21.0}}
    assert diag["mqtt_values"]["Scan.15"]["Id"]["value"]["counter"] == "**REDACTED**"
    assert diag["mqtt_values"]["Scan.15"]["Id"]["value"]["product"] == "0020328845"
    types = {e["type"] for e in diag["discovered_entities"]}
    assert "DiscoveredClimate" in types
    assert diag["polled_topics"]
