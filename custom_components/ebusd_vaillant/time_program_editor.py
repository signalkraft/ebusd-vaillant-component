"""Editable view of one weekly time program (currently: circulation).

One ``TimeProgramEditor`` per program is shared by the schedule sensor and the
select (weekday), number (slot count) and time (slot start/end) entities.  It is
the only subscriber to the program's ebusd read topics, keeps the data received
from the bus and writes changes back through the ``{Cc,Hwc,Z1}Timer_{Day}/set``
message:  ``slotindex;slotcount;start;end``.

Editors live on the coordinator, so they are dropped when the config entry is
unloaded.

Limits: HA ``time`` entities cannot hold ``24:00``, so an end of 24:00 is shown
as 23:59 and 23:59 is written as 24:00.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import time
from typing import TYPE_CHECKING, Any

from homeassistant.components import mqtt
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .discovery import TIMER_DAYS, TIMER_SLOTS_PER_DAY, DiscoveredTimeProgram, payload_values
from .time_program import (
    DAY_INDEX,
    DAY_KEYS,
    MINUTES_PER_DAY,
    _to_minutes,
    decode_payload,
    fmt_minutes,
    parse_slot_counts,
)

if TYPE_CHECKING:
    from .coordinator import EbusdCoordinator

_LOGGER = logging.getLogger(__name__)

# 10 minutes steps are currently the default in the offical vaillant app
TIME_STEP_MINUTES = 10
# Edits are collected and sent to the bus this many seconds after the last one
WRITE_DELAY_SECONDS = 10
DEFAULT_TEMPERATURE = 24.0


def to_time(value: str | None) -> time | None:
    """``HH:MM`` (24:00 allowed) -> datetime.time; 24:00 is shown as 23:59."""
    minutes = _to_minutes(value)
    if minutes is None:
        return None
    if minutes >= MINUTES_PER_DAY:
        return time(23, 59)
    return time(minutes // 60, minutes % 60)


def from_time(value: time) -> str:
    """datetime.time -> ``HH:MM``; 23:59 is written as 24:00."""
    # The controller only accepts 10-minute steps: snap to the nearest one.
    if value.hour == 23 and value.minute == 59:
        return fmt_minutes(MINUTES_PER_DAY)
    minutes = round((value.hour * 60 + value.minute) / TIME_STEP_MINUTES) * TIME_STEP_MINUTES
    return fmt_minutes(min(minutes, MINUTES_PER_DAY))


def get_editor(
    hass: HomeAssistant, coordinator: EbusdCoordinator, config: DiscoveredTimeProgram
) -> TimeProgramEditor:
    """Return the editor of *config*'s program for this config entry, creating it if needed."""
    editors = coordinator.time_program_editors
    editor = editors.get(config.key)
    if editor is None:
        editor = editors[config.key] = TimeProgramEditor(hass, config)
    return editor


class TimeProgramEditor:
    def __init__(self, hass: HomeAssistant, config: DiscoveredTimeProgram) -> None:
        self.hass = hass
        self.config = config
        self.label = config.name.removesuffix(" Time Program")
        self.selected_day: str = DAY_KEYS[dt_util.now().weekday()]
        self.counts: list[int] | None = None
        # day -> slot index -> (start, end) as "HH:MM" strings (None = unknown)
        self.slots: dict[str, list[tuple[str, str] | None]] = {
            d: [None] * TIMER_SLOTS_PER_DAY for d in DAY_KEYS
        }
        # day -> slot index -> target temperature (heating zones only)
        self.temps: dict[str, list[float | None]] = {
            d: [None] * TIMER_SLOTS_PER_DAY for d in DAY_KEYS
        }
        self.uses_temperature = config.program == "heating"
        # Data as last received from the bus, unaffected by staged edits
        # (read by the schedule sensor).
        self.bus_counts: list[int] | None = None
        self.bus_payloads: dict[str, list[Any]] = {
            day: [None] * len(topics) for day, topics in config.slots.items()
        }
        self.bus_received = False
        self._listeners: list[Callable[[], None]] = []
        self._bus_listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable[[], None]] = []
        self._users = 0
        # day -> (slots, count) edited locally, not yet sent to the bus
        self._pending: dict[str, tuple[list[tuple[str, str]], list[float | None], int]] = {}
        self._unsub_timer: Callable[[], None] | None = None
        timeframes_topic = config.timeframes.read_topic
        self._base, _, tf_name = timeframes_topic.rpartition("/")
        self._tf_name = tf_name
        self._msg_prefix = tf_name.removesuffix("_Timeframes").removesuffix("_Timeslots")

    # -- state ---------------------------------------------------------------

    @property
    def has_pending(self) -> bool:
        return bool(self._pending)

    @property
    def ready(self) -> bool:
        return self.counts is not None

    def count(self, day: str | None = None) -> int:
        day = day or self.selected_day
        if self.counts is None:
            return 0
        return min(self.counts[DAY_INDEX[day]], TIMER_SLOTS_PER_DAY)

    def slot(self, idx: int) -> tuple[str, str] | None:
        return self.slots[self.selected_day][idx]

    def temp(self, idx: int) -> float | None:
        return self.temps[self.selected_day][idx]

    @callback
    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def add_bus_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call *listener* whenever new data arrives from the bus."""
        self._bus_listeners.append(listener)
        return lambda: self._bus_listeners.remove(listener)

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def _notify_bus(self) -> None:
        self.bus_received = True
        for listener in list(self._bus_listeners):
            listener()

    @callback
    def select_day(self, day: str) -> None:
        self.selected_day = day
        self._notify()

    # -- lifecycle -----------------------------------------------------------

    async def async_acquire(self) -> None:
        self._users += 1
        if self._users > 1:
            return

        @callback
        def _on_counts(msg: mqtt.ReceiveMessage) -> None:
            counts = parse_slot_counts(decode_payload(msg.payload))
            if counts is not None:
                self.bus_counts = list(counts)
                if self.counts is not None:
                    for day in self._pending:  # keep staged counts
                        i = DAY_INDEX[day]
                        counts[i] = self.counts[i]
                self.counts = counts
                self._notify()
                self._notify_bus()

        self._unsubs.append(
            await mqtt.async_subscribe(self.hass, self.config.timeframes.read_topic, _on_counts)
        )
        for day, topics in self.config.slots.items():
            for idx, topic in enumerate(topics):
                self._unsubs.append(
                    await mqtt.async_subscribe(
                        self.hass, topic.read_topic, self._slot_handler(day, idx)
                    )
                )

    @callback
    def release(self) -> None:
        self._users -= 1
        if self._users <= 0:
            if self._pending:
                self.hass.async_create_task(self.async_flush())
            for unsub in self._unsubs:
                unsub()
            self._unsubs.clear()

    def _slot_handler(self, day: str, idx: int):
        @callback
        def _handle(msg: mqtt.ReceiveMessage) -> None:
            payload = decode_payload(msg.payload)
            self.bus_payloads[day][idx] = payload
            self._notify_bus()
            if day in self._pending:
                return  # staged edit not sent yet
            values = payload_values(payload)
            if len(values) >= 2 and _to_minutes(values[0]) is not None:
                self.slots[day][idx] = (str(values[0]), str(values[1]))
                if self.uses_temperature:
                    try:
                        self.temps[day][idx] = float(values[2])
                    except IndexError, TypeError, ValueError:
                        self.temps[day][idx] = None
                self._notify()

        return _handle

    # -- writing -------------------------------------------------------------

    @callback
    def _stage_day(
        self,
        day: str,
        slots: list[tuple[str, str]],
        temps: list[float | None],
        count: int | None = None,
    ) -> None:
        """Apply an edit locally and (re)start the send timer."""
        count = len(slots) if count is None else count
        for idx, slot in enumerate(slots):
            self.slots[day][idx] = slot
            self.temps[day][idx] = temps[idx]
        if self.counts is not None:
            self.counts[DAY_INDEX[day]] = count
        self._pending[day] = (slots, temps, count)
        if self._unsub_timer:
            self._unsub_timer()
        self._unsub_timer = async_call_later(self.hass, WRITE_DELAY_SECONDS, self._timer_fired)
        self._notify()

    @callback
    def _timer_fired(self, _now: Any) -> None:
        self._unsub_timer = None
        self.hass.async_create_task(self.async_flush())

    async def async_flush(self) -> None:
        """Send all staged days to the bus now."""
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None
        pending, self._pending = self._pending, {}
        for day, (slots, temps, count) in pending.items():
            await self._send_day(day, slots, temps, count)
        self._notify()

    async def _send_day(
        self, day: str, slots: list[tuple[str, str]], temps: list[float | None], count: int
    ) -> None:
        """Rewrite a whole day: slots 0..n-1 in order, each carrying the count.

        The controller ignores a lone slot write; it only accepts a day when all
        of its slots arrive in sequence (this is what the myVAILLANT app sends).
        """
        topic = f"{self._base}/{self._msg_prefix}_{TIMER_DAYS[DAY_INDEX[day]]}/set"
        for idx, (start, end) in enumerate(slots):
            payload = f"{idx};{count};{start};{end}"
            if self.uses_temperature:
                payload += f";{temps[idx] if temps[idx] is not None else DEFAULT_TEMPERATURE}"
            elif self.config.program == "hot_water":
                payload += ";-"  # the app sends "no slot temperature" for hot water
            _LOGGER.debug("Writing time program: %s <- %s", topic, payload)
            await mqtt.async_publish(self.hass, topic, payload)
        # ask ebusd to read the day back once (time programs are not polled)
        await mqtt.async_publish(self.hass, f"{self._base}/{self._tf_name}/get", "")
        for idx in range(len(slots)):
            await mqtt.async_publish(self.hass, f"{self.config.slots[day][idx].read_topic}/get", "")

    def _day_slots(self, day: str, count: int) -> list[tuple[str, str]]:
        """The first *count* slots of *day*; empty ones get a 10-minute default."""
        result: list[tuple[str, str]] = []
        for idx in range(count):
            start, end = self.slots[day][idx] or ("00:00", "00:00")
            s, e = _to_minutes(start), _to_minutes(end)
            if s is None or e is None or e <= s:
                # Empty slot: 10 minutes right after the previous slot.
                prev_end = _to_minutes(result[-1][1]) if result else None
                first = 8 * 60 if prev_end is None else prev_end + TIME_STEP_MINUTES
                if first + TIME_STEP_MINUTES > MINUTES_PER_DAY:
                    raise ServiceValidationError("No room left in the day for another slot")
                start, end = fmt_minutes(first), fmt_minutes(first + TIME_STEP_MINUTES)
            result.append((start, end))
        return result

    def _day_temps(self, day: str, count: int) -> list[float | None]:
        """Slot temperatures of *day*; unset ones copy the previous slot."""
        result: list[float | None] = []
        for idx in range(count):
            temp = self.temps[day][idx]
            if self.uses_temperature and temp is None:
                temp = result[-1] if result and result[-1] is not None else DEFAULT_TEMPERATURE
            result.append(temp)
        return result

    async def async_set_slot_temp(self, idx: int, temp: float) -> None:
        day = self.selected_day
        count = max(self.count(day), idx + 1)
        slots = self._day_slots(day, count)
        temps = self._day_temps(day, count)
        temps[idx] = temp
        self._stage_day(day, slots, temps)

    async def async_set_slot_time(
        self, idx: int, *, start: str | None = None, end: str | None = None
    ):
        day = self.selected_day
        count = max(self.count(day), idx + 1)
        slots = self._day_slots(day, count)
        current = slots[idx]
        new_start, new_end = start or current[0], end or current[1]
        s, e = _to_minutes(new_start), _to_minutes(new_end)
        if start and not end and s is not None and e is not None and e <= s:
            # Moving the start past the end: shift the end to keep the duration.
            old_s, old_e = _to_minutes(current[0]), _to_minutes(current[1])
            duration = old_e - old_s if old_s is not None and old_e is not None else 0
            e = min(s + max(duration, 1), MINUTES_PER_DAY)
            new_end = fmt_minutes(e)
        if s is None or e is None or e <= s:
            raise ServiceValidationError(
                f"End time must be after start time (got {new_start} - {new_end})"
            )
        slots[idx] = (new_start, new_end)
        self._stage_day(day, slots, self._day_temps(day, count))

    # -- whole days (calendar) -------------------------------------------------

    def day_entries(self, day: str) -> list[tuple[int, int, float | None]] | None:
        """Slots of *day* as (start, end, temperature), minutes after midnight.

        None while a slot within the day's count has not been read yet.
        """
        if self.counts is None:
            return None
        entries = []
        for idx in range(self.count(day)):
            slot = self.slots[day][idx]
            if slot is None:
                return None
            start, end = _to_minutes(slot[0]), _to_minutes(slot[1])
            if start is None or end is None or end <= start:
                continue
            temp = self.temps[day][idx] if self.uses_temperature else None
            entries.append((start, end, temp))
        return entries

    async def async_write_days(self, days: dict[str, list[tuple[int, int, float | None]]]) -> None:
        """Replace the slots of whole days and send them right away."""
        for day, entries in days.items():
            if entries:
                slots = [(fmt_minutes(s), fmt_minutes(e)) for s, e, _ in entries]
                self._stage_day(day, slots, [t for _, _, t in entries])
            else:
                first = self.slots[day][0] or ("00:00", "00:00")
                self._stage_day(day, [first], [self.temps[day][0]], count=0)
        await self.async_flush()

    async def async_set_count(self, count: int) -> None:
        """Change the number of slots of the selected day (whole day is sent after the delay)."""
        day = self.selected_day
        if count == 0:
            first = self.slots[day][0] or ("00:00", "00:00")
            self._stage_day(day, [first], self._day_temps(day, 1), count=0)
            return
        self._stage_day(day, self._day_slots(day, count), self._day_temps(day, count))
