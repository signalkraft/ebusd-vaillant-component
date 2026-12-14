"""Solar station PMS02 / VPM-S (ebusd circuit pms, issue #17)."""

from custom_components.ebusd_vaillant.discovery import DiscoveredSensor, _analyze

PREFIX = "ebusd"


def _v(value) -> dict:
    return {"value": {"value": value}}


PMS = {
    "Ntc1Sensor": _v(24.0),
    "Ntc2Sensor": _v(25.69),
    "Ntc3Sensor": _v(25.62),
    "Ntc4Sensor": _v(26.31),
    "SolPumpPower": _v(0),
    "SolPumpRelay": _v("off"),
    "CurrentVPMLoadingMode": _v(3),
    "YieldCurrentDay": _v(4),
    "YieldTotal": _v(1234),
}
HMU = {"YieldTotal": _v(5678), "WaterPressure": _v(1.6)}


def _sensors() -> dict[str, DiscoveredSensor]:
    entities = _analyze({"pms": PMS, "hmu": HMU}, PREFIX)
    return {e.key: e for e in entities if isinstance(e, DiscoveredSensor)}


def test_solar_device_sensors():
    sensors = _sensors()
    solar = {k: s for k, s in sensors.items() if k.startswith("pms_")}
    assert set(solar) == {
        "pms_solar_collector_flow_temp",
        "pms_solar_collector_return_temp",
        "pms_solar_buffer_flow_temp",
        "pms_solar_buffer_return_temp",
        "pms_solar_pump_power",
        "pms_solar_pump",
        "pms_solar_loading_mode",
        "pms_solar_yield_today",
        "pms_solar_yield_total",
    }
    assert {s.device_name for s in solar.values()} == {"Vaillant Solar"}
    flow = solar["pms_solar_collector_flow_temp"]
    assert flow.topic.read_topic == f"{PREFIX}/pms/Ntc1Sensor"
    assert (flow.unit, flow.device_class) == ("°C", "temperature")
    total = solar["pms_solar_yield_total"]
    assert (total.unit, total.device_class, total.state_class) == (
        "kWh",
        "energy",
        "total_increasing",
    )
    assert solar["pms_solar_loading_mode"].options == ("1", "2", "3", "4", "5", "6", "7")


def test_heat_pump_yield_unchanged():
    sensors = _sensors()
    # YieldTotal of the heat pump keeps its meaning; the solar one is separate.
    assert sensors["hmu_yieldtotal"].name == "Earned Environment Energy"
    assert "hmu_solar_yield_total" not in sensors
    assert not any(k.startswith("pms_") and "pressure" in k for k in sensors)
