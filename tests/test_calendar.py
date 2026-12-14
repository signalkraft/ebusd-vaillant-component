"""Calendar view of the time programs: events, create, update and delete."""

from datetime import datetime

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.ebusd_vaillant.const import DOMAIN
from tests.test_time_program import DAYS, DEVICE, PREFIX, TZ, _counts, _fire, _slot, _zone_messages

WEEKDAYS = "MO,TU,WE,TH,FR"


_CLIENT: dict = {}


@pytest.fixture
async def entry(hass, mqtt_mock, hass_client):
    _CLIENT["factory"] = hass_client
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(domain=DOMAIN, data={"mqtt_prefix": PREFIX})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await _fire(hass, _zone_messages())
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _calendar(hass, name: str = "heating_schedule") -> str:
    ids = [s.entity_id for s in hass.states.async_all("calendar") if s.entity_id.endswith(name)]
    assert len(ids) == 1, [s.entity_id for s in hass.states.async_all("calendar")]
    return ids[0]


async def _events(hass, start: str, end: str, name: str = "heating_schedule") -> list[dict]:
    """Events as the frontend gets them (REST API, with uid, recurrence_id and rrule)."""
    client = await _CLIENT["factory"]()
    start_iso = datetime.fromisoformat(start).replace(tzinfo=TZ).isoformat()
    end_iso = datetime.fromisoformat(end).replace(tzinfo=TZ).isoformat()
    resp = await client.get(
        f"/api/calendars/{_calendar(hass, name)}", params={"start": start_iso, "end": end_iso}
    )
    assert resp.status == 200, await resp.text()
    return [
        {**e, "start": e["start"]["dateTime"], "end": e["end"]["dateTime"]}
        for e in await resp.json()
    ]


async def _ws(hass, hass_ws_client, msg_type: str, **data) -> dict:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"calendar/event/{msg_type}", **data})
    return await client.receive_json()


def _writes(mqtt_client_mock) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for c in mqtt_client_mock.publish.call_args_list:
        if c.args[0].endswith("/set") and "Timer_" in c.args[0]:
            day = c.args[0].split("Timer_")[1].removesuffix("/set")
            out.setdefault(day, []).append(c.args[1])
    return out


async def test_events_of_a_day(hass, entry):
    events = await _events(hass, "2026-10-26 00:00:00", "2026-10-27 00:00:00")
    assert [(e["start"], e["end"], e["summary"]) for e in events] == [
        ("2026-10-26T06:00:00+01:00", "2026-10-26T08:00:00+01:00", "Heating to 21.0 °C"),
        ("2026-10-26T17:00:00+01:00", "2026-10-26T22:00:00+01:00", "Heating to 20.0 °C"),
    ]
    assert not await _events(hass, "2026-10-31 00:00:00", "2026-11-02 00:00:00")


async def test_state_shows_a_slot(hass, entry):
    state = hass.states.get(_calendar(hass))
    assert state.state in ("on", "off")
    assert state.attributes["message"].startswith("Heating to ")
    assert state.attributes["start_time"].endswith(("06:00:00", "17:00:00"))


async def test_create_on_two_days(hass, entry, hass_ws_client, mqtt_client_mock):
    mqtt_client_mock.publish.reset_mock()
    resp = await _ws(
        hass,
        hass_ws_client,
        "create",
        entity_id=_calendar(hass),
        event={
            "summary": "Heating to 22 °C",
            "dtstart": "2026-10-26T12:00:00+01:00",
            "dtend": "2026-10-26T13:04:00+01:00",
            "rrule": "FREQ=WEEKLY;BYDAY=MO,SA",
        },
    )
    assert resp["success"], resp
    assert _writes(mqtt_client_mock) == {
        "Monday": ["0;3;06:00;08:00;21.0", "1;3;12:00;13:00;22.0", "2;3;17:00;22:00;20.0"],
        "Saturday": ["0;1;12:00;13:00;22.0"],
    }


async def test_update_series_times_and_temperature(hass, entry, hass_ws_client, mqtt_client_mock):
    events = await _events(hass, "2026-10-26 00:00:00", "2026-10-26 12:00:00")
    assert events[0]["rrule"] == f"FREQ=WEEKLY;BYDAY={WEEKDAYS}"
    mqtt_client_mock.publish.reset_mock()
    resp = await _ws(
        hass,
        hass_ws_client,
        "update",
        entity_id=_calendar(hass),
        uid=events[0]["uid"],
        recurrence_id=events[0]["recurrence_id"],
        recurrence_range="THISANDFUTURE",
        event={
            "summary": "Heating to 21,5°C",
            "dtstart": "2026-10-26T06:30:00+01:00",
            "dtend": "2026-10-26T08:00:00+01:00",
            "rrule": f"FREQ=WEEKLY;BYDAY={WEEKDAYS}",
        },
    )
    assert resp["success"], resp
    writes = _writes(mqtt_client_mock)
    assert set(writes) == set(DAYS[:5])
    assert writes["Friday"] == ["0;2;06:30;08:00;21.5", "1;2;17:00;22:00;20.0"]


async def test_update_drops_a_weekday(hass, entry, hass_ws_client, mqtt_client_mock):
    events = await _events(hass, "2026-10-26 00:00:00", "2026-10-26 12:00:00")
    mqtt_client_mock.publish.reset_mock()
    resp = await _ws(
        hass,
        hass_ws_client,
        "update",
        entity_id=_calendar(hass),
        uid=events[0]["uid"],
        recurrence_id=events[0]["recurrence_id"],
        recurrence_range="THISANDFUTURE",
        event={
            "summary": "Heating to 21 °C",
            "dtstart": "2026-10-26T06:00:00+01:00",
            "dtend": "2026-10-26T08:00:00+01:00",
            "rrule": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH",
        },
    )
    assert resp["success"], resp
    assert _writes(mqtt_client_mock) == {"Friday": ["0;1;17:00;22:00;20.0"]}


async def test_delete_series(hass, entry, hass_ws_client, mqtt_client_mock):
    events = await _events(hass, "2026-10-26 12:00:00", "2026-10-27 00:00:00")
    mqtt_client_mock.publish.reset_mock()
    resp = await _ws(
        hass,
        hass_ws_client,
        "delete",
        entity_id=_calendar(hass),
        uid=events[0]["uid"],
        recurrence_id=events[0]["recurrence_id"],
        recurrence_range="THISANDFUTURE",
    )
    assert resp["success"], resp
    writes = _writes(mqtt_client_mock)
    assert set(writes) == set(DAYS[:5])
    assert writes["Monday"] == ["0;1;06:00;08:00;21.0"]


async def test_until_midnight(hass, entry, hass_ws_client, mqtt_client_mock):
    mqtt_client_mock.publish.reset_mock()
    resp = await _ws(
        hass,
        hass_ws_client,
        "create",
        entity_id=_calendar(hass),
        event={
            "summary": "Heating to 19 °C",
            "dtstart": "2026-10-31T22:00:00+01:00",
            "dtend": "2026-11-01T00:00:00+01:00",
            "rrule": "FREQ=WEEKLY",
        },
    )
    assert resp["success"], resp
    assert _writes(mqtt_client_mock) == {"Saturday": ["0;1;22:00;24:00;19.0"]}


@pytest.mark.parametrize(
    ("event", "error"),
    [
        (
            {"dtstart": "2026-10-26T07:00:00+01:00", "dtend": "2026-10-26T09:00:00+01:00"},
            "overlap",
        ),
        (
            {"dtstart": "2026-10-26T10:00:00+01:00", "dtend": "2026-10-26T11:00:00+01:00", "x": 1},
            "",
        ),
        (
            {
                "dtstart": "2026-10-26T10:00:00+01:00",
                "dtend": "2026-10-26T11:00:00+01:00",
                "summary": "Warm",
            },
            "temperature",
        ),
        (
            {
                "dtstart": "2026-10-26T10:00:00+01:00",
                "dtend": "2026-10-26T11:00:00+01:00",
                "rrule": "FREQ=WEEKLY;COUNT=3",
            },
            "without an end",
        ),
    ],
)
async def test_create_rejected(hass, entry, hass_ws_client, mqtt_client_mock, event, error):
    event = {"summary": "Heating to 21 °C", "rrule": "FREQ=WEEKLY;BYDAY=MO", **event}
    event.pop("x", None)
    if not error:
        # a third slot is fine, a fourth is not
        await _ws(
            hass,
            hass_ws_client,
            "create",
            entity_id=_calendar(hass),
            event={
                **event,
                "dtstart": "2026-10-26T12:00:00+01:00",
                "dtend": "2026-10-26T13:00:00+01:00",
            },
        )
        error = "supports 3"
    mqtt_client_mock.publish.reset_mock()
    resp = await _ws(hass, hass_ws_client, "create", entity_id=_calendar(hass), event=event)
    assert not resp["success"]
    assert error in resp["error"]["message"]
    assert _writes(mqtt_client_mock) == {}


async def test_single_occurrence_rejected(hass, entry, hass_ws_client, mqtt_client_mock):
    events = await _events(hass, "2026-10-26 00:00:00", "2026-10-26 12:00:00")
    mqtt_client_mock.publish.reset_mock()
    resp = await _ws(
        hass,
        hass_ws_client,
        "delete",
        entity_id=_calendar(hass),
        uid=events[0]["uid"],
        recurrence_id=events[0]["recurrence_id"],
    )
    assert not resp["success"]
    assert "all events of the series" in resp["error"]["message"]


async def test_hot_water_calendar(hass, entry, hass_ws_client, mqtt_client_mock):
    import json

    from homeassistant.helpers import entity_registry as er  # noqa: F401
    from pytest_homeassistant.common import async_fire_mqtt_message

    msgs = {
        "HwcOpMode": {"value": {"value": "auto"}},
        "HwcTempDesired": {"value": {"value": 55}},
        "HwcTimer_Timeframes": _counts(1, 1, 1, 1, 1, 1, 1),
        **{f"HwcTimer_{day}0": _slot("06:00", "19:00") for day in DAYS},
    }
    for _ in range(2):
        for name, payload in msgs.items():
            async_fire_mqtt_message(hass, f"{PREFIX}/{DEVICE}/{name}", json.dumps(payload))
        await hass.async_block_till_done()
    name = "hot_water_schedule"
    events = await _events(hass, "2026-10-26 00:00:00", "2026-10-27 00:00:00", name)
    assert [(e["summary"], e["rrule"]) for e in events] == [
        ("Hot water", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR,SA,SU")
    ]
    mqtt_client_mock.publish.reset_mock()
    resp = await _ws(
        hass,
        hass_ws_client,
        "update",
        entity_id=_calendar(hass, name),
        uid=events[0]["uid"],
        recurrence_id=events[0]["recurrence_id"],
        recurrence_range="THISANDFUTURE",
        event={
            "summary": "Hot water",
            "dtstart": "2026-10-26T06:00:00+01:00",
            "dtend": "2026-10-26T19:10:00+01:00",
            "rrule": "FREQ=DAILY",
        },
    )
    assert resp["success"], resp
    writes = _writes(mqtt_client_mock)
    assert len(writes) == 7
    assert writes["Sunday"] == ["0;1;06:00;19:10;-"]
