"""Temperature member compatibility across Home Assistant versions.

Home Assistant 2026.11 renamed the climate and water heater temperature members
to ``native_*`` and reports entities that still provide the old names.  The
manifest still allows older releases, which only read the old names.  A class
providing both the ``native_*`` and the old name is not reported, so this mixin
stores the values under the ``native_*`` names and serves the old names as
aliases.  It must come before ``ClimateEntity`` / ``WaterHeaterEntity`` in the
bases.
"""

from __future__ import annotations

from homeassistant.const import UnitOfTemperature


class NativeTemperatureMixin:
    """Serve ``native_*`` temperatures under both the new and the old names."""

    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_temperature_unit = UnitOfTemperature.CELSIUS

    @property
    def native_current_temperature(self) -> float | None:
        return getattr(self, "_attr_native_current_temperature", None)

    @property
    def native_target_temperature(self) -> float | None:
        return getattr(self, "_attr_native_target_temperature", None)

    @property
    def native_target_temperature_high(self) -> float | None:
        return getattr(self, "_attr_native_target_temperature_high", None)

    @property
    def native_target_temperature_low(self) -> float | None:
        return getattr(self, "_attr_native_target_temperature_low", None)

    # Names read by Home Assistant < 2026.11
    current_temperature = native_current_temperature
    target_temperature = native_target_temperature
    target_temperature_high = native_target_temperature_high
    target_temperature_low = native_target_temperature_low
