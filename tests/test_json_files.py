"""Translation and icon files: no key may appear twice (the last one would win)."""

import json
from pathlib import Path

import pytest

COMPONENT = Path(__file__).parent.parent / "custom_components" / "ebusd_vaillant"
FILES = [
    COMPONENT / "strings.json",
    COMPONENT / "icons.json",
    *sorted(COMPONENT.glob("translations/*.json")),
]


def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    duplicates = {k for k in keys if keys.count(k) > 1}
    assert not duplicates, f"duplicate keys: {duplicates}"
    return dict(pairs)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_no_duplicate_keys(path):
    json.loads(path.read_text(), object_pairs_hook=_no_duplicates)
