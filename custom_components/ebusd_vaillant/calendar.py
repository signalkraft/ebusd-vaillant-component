"""Calendar view of the weekly time programs: create, move and delete slots.

Every slot is a weekly recurring event. Slots that are the same on several
weekdays are shown as one series (``BYDAY=MO,TU,...``); editing or deleting a
series changes all of its weekdays. The slot temperature of a heating program
is part of the event title, e.g. "Heating to 21.5 °C".
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityFeature,
    CalendarEvent,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import EbusdCoordinator
from .device import build_device_info
from .discovery import TIMER_SLOTS_PER_DAY, DiscoveredTimeProgram
from .time_program import DAY_KEYS, MINUTES_PER_DAY
from .time_program_editor import TIME_STEP_MINUTES, TimeProgramEditor, get_editor
from .time_program_entities import editable

Entry = tuple[int, int, float | None]  # start, end (minutes after midnight), temperature

RFC_DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
THIS_AND_FUTURE = "THISANDFUTURE"
MIN_TEMP, MAX_TEMP = 5.0, 30.0
_TEMP = re.compile(r"(\d+(?:[.,]\d+)?)\s*°?\s*C?")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: EbusdCoordinator = hass.data[DOMAIN][entry.entry_id]
    seen: set[str] = set()

    def _on_discover(entities: list) -> None:
        new = []
        for e in entities:
            if editable(e) and e.key not in seen:
                seen.add(e.key)
                new.append(EbusdTimeProgramCalendar(hass, coordinator, e))
        if new:
            async_add_entities(new)

    coordinator.add_listener(_on_discover)


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


class EbusdTimeProgramCalendar(CalendarEntity):
    """Weekly time program of a zone, the hot water or the circulation as a calendar."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_supported_features = (
        CalendarEntityFeature.CREATE_EVENT
        | CalendarEntityFeature.DELETE_EVENT
        | CalendarEntityFeature.UPDATE_EVENT
    )

    def __init__(
        self, hass: HomeAssistant, coordinator: EbusdCoordinator, config: DiscoveredTimeProgram
    ) -> None:
        self.hass = hass
        self._config = config
        self._editor: TimeProgramEditor = get_editor(hass, coordinator, config)
        label = config.name.removesuffix("Time Program").strip()
        self._attr_name = f"{label} Schedule".strip()
        self._attr_unique_id = f"ebusd_tp_calendar_{config.key}"
        self._attr_device_info = build_device_info(config)

    async def async_added_to_hass(self) -> None:
        await self._editor.async_acquire()
        self.async_on_remove(self._editor.add_listener(self._changed))
        self.async_on_remove(self._editor.release)

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self._editor.ready

    # -- reading -------------------------------------------------------------

    def _entries(self, day: str) -> list[Entry]:
        return self._editor.day_entries(day) or []

    def _series(self, entry: Entry) -> list[str]:
        """Weekdays that have the same slot."""
        return [day for day in DAY_KEYS if entry in self._entries(day)]

    def _summary(self, temp: float | None) -> str:
        if self._editor.uses_temperature:
            return f"Heating to {temp if temp is not None else MIN_TEMP:.1f} °C"
        return "Circulation" if self._config.program == "circulation" else "Hot water"

    def _event(self, day: str, idx: int, entry: Entry, on: date) -> CalendarEvent:
        start, end, temp = entry
        midnight = datetime.combine(on, time(), tzinfo=dt_util.get_default_time_zone())
        rrule_days = ",".join(RFC_DAYS[DAY_KEYS.index(d)] for d in self._series(entry))
        description = "Repeats every week. Change the times or weekdays"
        if self._editor.uses_temperature:
            description += ", or the temperature in the title"
        return CalendarEvent(
            start=midnight + timedelta(minutes=start),
            end=midnight + timedelta(minutes=end),
            summary=self._summary(temp),
            description=description + ".",
            uid=f"{day}_{idx}_{on.isoformat()}",
            recurrence_id=f"{day}_{idx}",
            rrule=f"FREQ=WEEKLY;BYDAY={rrule_days}",
        )

    def _events_between(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        events = []
        day = dt_util.as_local(start).date() - timedelta(days=1)
        last = dt_util.as_local(end).date()
        while day <= last:
            key = DAY_KEYS[day.weekday()]
            for idx, entry in enumerate(self._entries(key)):
                event = self._event(key, idx, entry, day)
                if event.end > start and event.start < end:
                    events.append(event)
            day += timedelta(days=1)
        return events

    @property
    def event(self) -> CalendarEvent | None:
        now = dt_util.now()
        events = self._events_between(now, now + timedelta(days=8))
        return min(events, key=lambda e: e.start) if events else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        return self._events_between(start_date, end_date)

    # -- writing -------------------------------------------------------------

    def _new_entry(self, values: dict[str, Any]) -> Entry:
        start, end = values.get("dtstart"), values.get("dtend")
        if not isinstance(start, datetime) or not isinstance(end, datetime):
            raise ServiceValidationError("A time program slot needs a start and end time")
        start, end = dt_util.as_local(start), dt_util.as_local(end)
        s = start.hour * 60 + start.minute
        if end.date() == start.date():
            e = end.hour * 60 + end.minute
        elif end.date() == start.date() + timedelta(days=1) and end.time() == time():
            e = MINUTES_PER_DAY
        else:
            raise ServiceValidationError("A time program slot must end on the day it starts")
        # The controller only accepts 10-minute steps.
        s = round(s / TIME_STEP_MINUTES) * TIME_STEP_MINUTES
        e = min(round(e / TIME_STEP_MINUTES) * TIME_STEP_MINUTES, MINUTES_PER_DAY)
        if e <= s:
            raise ServiceValidationError("The end must be at least 10 minutes after the start")
        temp = None
        if self._editor.uses_temperature:
            match = _TEMP.search(str(values.get("summary") or ""))
            if match is None:
                raise ServiceValidationError(
                    "Put the temperature in the title, for example 'Heating to 21.5 °C'"
                )
            temp = float(match.group(1).replace(",", "."))
            if not MIN_TEMP <= temp <= MAX_TEMP:
                raise ServiceValidationError(
                    f"The temperature must be between {MIN_TEMP:g} and {MAX_TEMP:g} °C"
                )
        return s, e, temp

    @staticmethod
    def _days(values: dict[str, Any]) -> list[str]:
        rrule = values.get("rrule")
        if not rrule:
            raise ServiceValidationError(
                "Time programs repeat every week: choose a weekly repetition and the weekdays"
            )
        parts = dict(p.split("=", 1) for p in str(rrule).split(";") if "=" in p)
        if parts.keys() & {"COUNT", "UNTIL"} or parts.get("INTERVAL", "1") != "1":
            raise ServiceValidationError("Time programs repeat every week without an end")
        if parts.get("FREQ") == "DAILY":
            return list(DAY_KEYS)
        if parts.get("FREQ") != "WEEKLY":
            raise ServiceValidationError("Time programs repeat daily or weekly")
        if "BYDAY" not in parts:
            return [DAY_KEYS[dt_util.as_local(values["dtstart"]).weekday()]]
        days = []
        for code in parts["BYDAY"].split(","):
            code = code.strip().upper()[-2:]
            if code not in RFC_DAYS:
                raise ServiceValidationError(f"Unknown weekday {code} in the repetition")
            days.append(DAY_KEYS[RFC_DAYS.index(code)])
        return days

    def _current(self, day: str) -> list[Entry]:
        entries = self._editor.day_entries(day)
        if entries is None:
            raise ServiceValidationError(
                "The time program has not been read completely yet, try again in a minute"
            )
        return list(entries)

    def _parse_uid(self, uid: str) -> tuple[str, Entry]:
        try:
            day, idx, _ = uid.split("_", 2)
            return day, self._current(day)[int(idx)]
        except (ValueError, IndexError) as err:  # fmt: skip
            raise ServiceValidationError("This slot no longer exists, reload the calendar") from err

    async def _write(self, changes: dict[str, list[Entry]]) -> None:
        days = {}
        for day, entries in changes.items():
            entries = sorted(entries)
            name = day.capitalize()
            if len(entries) > TIMER_SLOTS_PER_DAY:
                raise ServiceValidationError(
                    f"{name} would have {len(entries)} periods, the controller supports "
                    f"{TIMER_SLOTS_PER_DAY}"
                )
            for (s1, e1, _), (s2, e2, _) in zip(entries, entries[1:], strict=False):
                if s2 < e1:
                    raise ServiceValidationError(
                        f"Periods overlap on {name}: {_hhmm(s1)}-{_hhmm(e1)} and "
                        f"{_hhmm(s2)}-{_hhmm(e2)}"
                    )
            if entries != self._current(day):
                days[day] = entries
        if days:
            await self._editor.async_write_days(days)

    @staticmethod
    def _require_series(recurrence_id: str | None, recurrence_range: str | None) -> None:
        if recurrence_id and recurrence_range != THIS_AND_FUTURE:
            raise ServiceValidationError(
                "The time program repeats every week: change all events of the series"
            )

    async def async_create_event(self, **kwargs: Any) -> None:
        entry = self._new_entry(kwargs)
        await self._write({day: [*self._current(day), entry] for day in self._days(kwargs)})

    async def async_update_event(
        self,
        uid: str,
        event: dict[str, Any],
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        self._require_series(recurrence_id, recurrence_range)
        _, old = self._parse_uid(uid)
        old_days = self._series(old)
        new = self._new_entry(event)
        new_days = self._days(event) if event.get("rrule") else old_days
        changes = {}
        for day in DAY_KEYS:
            if day not in old_days and day not in new_days:
                continue
            entries = self._current(day)
            if day in old_days:
                entries.remove(old)
            if day in new_days:
                entries.append(new)
            changes[day] = entries
        await self._write(changes)

    async def async_delete_event(
        self,
        uid: str,
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        self._require_series(recurrence_id, recurrence_range)
        _, old = self._parse_uid(uid)
        changes = {}
        for day in self._series(old):
            entries = self._current(day)
            entries.remove(old)
            changes[day] = entries
        await self._write(changes)
