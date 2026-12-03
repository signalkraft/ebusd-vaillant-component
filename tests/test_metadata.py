"""Tests for DeviceInfo construction and released version metadata."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from homeassistant.helpers.typing import Undefined

import custom_components.ebusd_vaillant.device as device_module
from custom_components.ebusd_vaillant.device import PARENT_DEVICE_IDS, build_device_info

ROOT = Path(__file__).parent.parent


class _Config:
    device_key = "ctlv2_zone1"
    parent_key = "ebusd-test"
    device_name = "Vaillant Zone 1"
    manufacturer = ""
    model = ""
    sw_version = ""
    hw_version = ""


def test_build_device_info_uses_via_device_id_when_supported(monkeypatch):
    monkeypatch.setattr(device_module, "_SUPPORTS_VIA_DEVICE_ID", True)
    PARENT_DEVICE_IDS["ebusd-test"] = "parent-device-id"
    try:
        info = build_device_info(_Config())
    finally:
        PARENT_DEVICE_IDS.pop("ebusd-test", None)
    assert info.via_device_id == "parent-device-id"
    assert info.via_device is Undefined


def test_build_device_info_falls_back_to_via_device(monkeypatch):
    monkeypatch.setattr(device_module, "_SUPPORTS_VIA_DEVICE_ID", False)
    info = build_device_info(_Config())
    assert info.via_device == ("ebusd_vaillant", "ebusd-test")
    assert info.via_device_id is Undefined


def test_manifest_and_pyproject_versions_match():
    manifest = json.loads((ROOT / "custom_components/ebusd_vaillant/manifest.json").read_text())
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert manifest["version"] == pyproject["project"]["version"]
    assert manifest["version"] == "1.1.1"
