# MQTT Entity Mapping

This page documents every MQTT topic the component subscribes to and how it
maps to Home Assistant entities and controls.

## Topic structure

All topics follow the same pattern:

```
{prefix}/{device_id}/{message_name}       # read (subscribed)
{prefix}/{device_id}/{message_name}/set   # write (published)
```

The default prefix is `ebusd`. The `device_id` is the ebusd device identifier
(e.g. `700` for a boiler). Each message payload is JSON with
dot-notation fields, typically `value.value`.

### Setpoint writes

The controller stores setpoints in EEPROM, which wears with every write. Target
temperatures (hot water, cooling, flow limits, quick veto) are therefore
written with a guard per topic:

* A value equal to the current one is not written.
* The first change is written at once. Further changes within 10 seconds, such
  as dragging a slider, are combined, and only the last one is written.
* Mode, boost and away changes are written at once.

## HVAC mode translation

Heating and cooling use separate ebusd topics. The heating mode comes from
`Z{n}OpMode` (or `z{n}OpModeHeating`), the cooling mode from
`Z{n}OpModeCooling` (`Z{n}CoolingOpMode` in newer definitions):

| ebusd heating value | HA HVAC mode |
|---|---|
| `auto` | `auto` |
| `day` / `manual` | `heat` |
| `night` | `cool` |
| `heat` | `heat` |
| `cool` | `cool` |
| `off` | `off` |

| ebusd cooling value | Meaning | HA HVAC mode |
|---|---|---|
| `day` / `manual` | Manual cooling | `cool` |
| `auto` | Scheduled cooling | `auto` |
| `off` | Cooling off | `off` |

Selecting **Heat** writes `day` to the heating topic. Selecting **Cool** writes
`day` to `Z{n}OpModeCooling`; **Auto** and **Off** write the same value to both
topics when they exist. Systems without a cooling topic do not offer `cool`.

For water heaters, the raw ebusd operation mode values (`auto`, `day`, `off`)
are passed through directly.  When `HwcSFMode` is available, an additional
`boost` mode is added to the operation list.

### Newer controller definitions

The TypeSpec-based ebusd definitions (2025+, e.g. `15.ctlv2`, `15.ctlv3`,
`15.basv2`) name manual mode `manual` instead of `day`, have no `night` value
and rename `Z{n}DayTemp` to `Z{n}ManualTemp`. The integration detects this per
controller, from the first `manual`/`day`/`night` value it reads or from
`Z{n}ManualTemp` without `Z{n}DayTemp`, and writes `manual` instead of `day`.
The water heater then offers `auto`, `manual` and `off`.

## Supported device names

Entity discovery works for any circuit that publishes the expected messages.
At startup the integration reads a few typical messages of common circuit
names once, including `ctlv2`, `ctlv3`, `hmu`, `hmux0`, `hmu0`, `bai`, `bai00`,
`700`, `720`, `vr_70`, `vr_71`, `vwz` and `vwzio`. Additional circuit names are
read automatically as soon as ebusd publishes any message for them.

ebusd only publishes a message after something requested it, so after ebusd
restarts it knows no values. For each circuit ebusd publishes messages for, the
integration therefore reads every message name listed on this page once. Messages
of discovered entities then get a poll priority, so ebusd keeps them current.

## Preset modes

The component exposes two preset modes on climate entities:

| Preset | HA constant | Mechanism |
|---|---|---|
| None | `PRESET_NONE` | No active override |
| Boost | `PRESET_BOOST` | Quick veto is active  -  set via target temperature change |
| Away | `PRESET_AWAY` | Holiday period is active  -  set via `async_set_preset_mode` |

Away mode sets a 7-day holiday period starting from today. Boost is triggered
automatically when a target temperature is set in `auto` mode (writes quick
veto temperature + 3-hour duration).

Controllers with the newer definitions report the zone state in `Z{n}Status`.
When it has a known value it decides the presets and the Quick Veto / Away Mode
switches: `veto` is Boost, `holidayaway` is Away, anything else none. The value
is also shown as the `zone_status` attribute. Without it, `Z{n}SFMode` decides
Boost (`veto`), and only without both the quick veto end and the holiday dates
decide: the controller keeps the old end date and time when a quick veto ends
early.

Ending Boost writes `auto` to `Z{n}SFMode`, which ends the quick veto right
away. Without that message the integration writes duration `0` and a past end
date, which some controllers only apply after 30 minutes.

## Heating zones (Z1-Z4)

Climate entities are created for each heating zone that has both a
`Z{n}OpMode` and a non-null `Z{n}RoomTemp` value. The zone index ranges from
1 to 4.

| MQTT message | Field | Access | HA control / attribute |
|---|---|---|---|
| `Z{n}OpMode` | `value.value` | read/write | HVAC mode (heating) |
| `Z{n}OpModeCooling` / `Z{n}CoolingOpMode` | `value.value` | read/write | HVAC mode `cool` (manual cooling) |
| `Z{n}RoomTemp` | `value.value` | read | Current temperature |
| `RunDataStatuscode`, `Status01` (heat pump) | `value.value`, `pumpstate.value` | read | `hvac_action`, see [heat pump activity](entities.md#heat-pump-activity) |
| `Z{n}RoomHumidity` / `z{n}RoomHumidity` | `value.value` | read | Room humidity sensor |
| `Z{n}DayTemp` / `Z{n}ManualTemp` | `value.value` | read/write | Target temperature (or low in range mode) |
| `Z{n}ActualRoomTempDesired` / `Z{n}TempDesired` | `value.value` | read | Effective target, see below |
| `Z{n}Status` | `value.value` | read | Presets and `zone_status` attribute |
| `Z{n}SFMode` | `value.value` | read/write | Boost while `veto`; `auto` ends it |
| `Z{n}NightTemp` | `value.value` | read/write | Target temperature low |
| `Z{n}CoolingTemp` | `value.value` | read/write | Target temperature high |
| `CoolingStartDate` | `day`/`month`/`year` | read/write | Cooling season start |
| `CoolingEndDate` | `day`/`month`/`year` | read/write | Cooling season end |
| `Z{n}HolidayStartPeriod` | `value.value` | read/write | Preset "away" start |
| `Z{n}HolidayEndPeriod` | `value.value` | read/write | Preset "away" end |
| `Z{n}QuickVetoTemp` | `value.value` | read/write | Boost target temperature |
| `Z{n}QuickVetoDuration` | `value.value` | read/write | Boost duration (hours); write `0` to cancel |
| `Z{n}QuickVetoEndDate` | `value.value` | read/write | Boost end date; write `01.01.2015` to cancel |
| `Z{n}QuickVetoEndTime` | `value.value` | read/write | Boost end time; write `00:00:00` to cancel |

### Cooling

Cooling is offered for a zone when the system reports it (`Hc{n}CoolingEnabled`,
`ActiveCoolingEnabled`, a positive `YieldCooling`, `SetMode.releasecooling` or a
`cool_*` status code). The option `cooling` can force it on or off. Without
cooling, a zone exposes a single target temperature and no `cool` HVAC mode.

The controller's **manual cooling for several days** feature is exposed with:

| Service | Effect |
|---|---|
| `ebusd_vaillant.set_cooling_for_days` | Writes today as `CoolingStartDate` and today + duration as `CoolingEndDate`, then selects manual cooling (`Z{n}OpModeCooling = day`) |
| `ebusd_vaillant.cancel_cooling_for_days` | Writes past dates (`1;1;19`) and `Z{n}OpModeCooling = off` |

`CoolingStartDate` / `CoolingEndDate` are also available as date entities. When
ebusd publishes them as structured messages, writes use a JSON object with
`day`, `month` and `year` (two-digit year).

### Temperature control strategies

Depending on which temperature messages are available, the climate entity
adapts:

| Available messages | HA feature | Behavior |
|---|---|---|
| `Z{n}DayTemp` only | Target temperature | Set temp :material-arrow-right: writes `Z{n}QuickVetoTemp` + 3h duration (boost) |
| `Z{n}DayTemp` + `Z{n}NightTemp` | Target temperature range | High = `DayTemp`, low = `NightTemp`; low change triggers boost |
| `Z{n}DayTemp` + `Z{n}CoolingTemp` | Target temperature range | High = `CoolingTemp`, low = `DayTemp`; low change triggers boost |

The effective target (`Z{n}ActualRoomTempDesired`, `Z{n}TempDesired` in newer
definitions) is what the zone heats to right now, set by the time program or a
quick veto. With a single target it is shown as the target temperature; with a
range it is the `effective_target_temperature` attribute. It is left out while
the zone is off or `Z{n}Status` is `off` or `ventilation`. Some controllers leave
`Z{n}DayTemp` empty: then the effective target takes its place.

## Water heater

A water heater entity is created when both `HwcOpMode` and `HwcTempDesired`
are present.

| MQTT message | Field | Access | HA control / attribute |
|---|---|---|---|
| `HwcOpMode` | `value.value` | read/write | Operation mode (`auto`, `day` or `manual`, `off`) |
| `HwcTempDesired` | `value.value` | read/write | Target temperature |
| `HwcStorageTemp` | `value.value` | read | Current temperature |
| `HwcStorageTempBottom` | `value.value` | read | Current temperature (fallback) |
| `HwcStorageTempTop` | `value.value` | read | Current temperature (fallback) |
| `HwcSFMode` | `value.value` | read/write | Boost operation mode (`auto`, `load`) |
| `RunDataStatuscode`, `Status01` (heat pump) | `value.value`, `pumpstate.value` | read | Attribute `heating` (cylinder loading) |
| `HwcHolidayStartPeriod` | `value.value` | read/write | Away mode start |
| `HwcHolidayEndPeriod` | `value.value` | read/write | Away mode end |

Current temperature is read from the first available message in the order:
`HwcStorageTemp` → `HwcStorageTempBottom` → `HwcStorageTempTop`.

### Boost operation

When `HwcSFMode` is present, an additional `boost` operation mode is added to
the water heater's operation list, and a dedicated **Hot Water Boost** switch
entity is created.

| Control | Mechanism |
|---|---|
| Operation mode `boost` / Switch turn on | Writes `load` to `HwcSFMode/set` |
| Operation mode `auto`/`day`/`off` / Switch turn off | Writes `auto` to `HwcSFMode/set` |
| State display | Shows `boost` when `HwcSFMode` is `load`, falls back to actual `HwcOpMode` value otherwise |

The underlying `HwcOpMode` is not changed when boost is activated; the water
heater continues to show its normal operation mode once boost is turned off.

## Pressure sensor

A pressure sensor entity is created when `WaterPressure` is present.

| MQTT message | Field | Access | HA control / attribute |
|---|---|---|---|
| `WaterPressure` | `value.value` | read | Native value (unit: bar) |

## Heat pump sensors and faults

See [Entities](entities.md#heat-pump-sensors) for the full list. Single-value
messages are read from `value.value`; values of `Status01` (flow temperature
`temp`, return temperature `temp_1`, compressor state `pumpstate`) and the
five slots of `Currenterror` (`error`, `error_1`, ...) from their named fields.

## Poll priorities

ebusd only keeps a value current when something asks it to poll the message.
The integration sends `?N` to `{prefix}/{device}/{message}/get` once per
message (again after ebusd restarts, detected from `global/uptime`):

| Priority | Messages |
|---|---|
| `?1` | Values of climate, water heater, number and switch entities, live sensor values (status, compressor speed and modulation, air inlet temperature, pump power, flow) |
| `?5` | Counters (`RunStats*`), `Status01` and `Currenterror`. The system controller and the VR 921 gateway read the last two on their own, so ebusd mostly updates them from bus traffic |
| none | Sensors disabled by default, until you enable them |
| none | Time programs: read once, again after ebusd restarts, after a change from Home Assistant and every hour |

ebusd polls one message per poll interval (`--pollinterval`, default 5 s);
priority `N` is polled every `N`th round. Systems with many entities may want a
shorter interval.

## Time programs

A read-only **Time Program** sensor is created for each weekly schedule the
controller exposes (ctlv2 / VRC 720, `b555` messages from `15.ctlv2.csv`):

| Program | MQTT messages | Placed on | Created when |
|---|---|---|---|
| Heating | `Z{n}Timer_*` | Zone device | Zone climate entity exists and a `Z{n}Timer_*` message is present |
| Hot water | `HwcTimer_*` | Hot Water device | A `HwcTimer_*` message is present |
| Circulation | `CcTimer_*` | Hot Water device | A `CcTimer_*` message is present and at least one day has a slot |

| MQTT message | Fields | Access | Meaning |
|---|---|---|---|
| `Z{n}Timer_Timeframes` / `Z{n}Timer_Timeslots` | `slotcount` ... `slotcount_6` | read | Active slots per day, Monday first |
| `Z{n}Timer_{Day}{0..2}` | `htm`, `htm_1`, `slottemp` | read | Slot start, end (`24:00` = midnight) and target temperature |

Only the first `slotcount` slots of a day are used, since the controller keeps
stale values in unused slot registers. Circulation slots have no temperature.

The sensor state is `active` while the current time lies inside a slot, and
`inactive` otherwise. Attributes:

| Attribute | Example |
|---|---|
| `schedule` | `{"monday": [{"start": "06:00", "end": "22:00", "temperature": 21.0}], ...}` |
| `slot_start`, `slot_end` | `06:00`, `22:00` (`null` outside a slot) |
| `slot_temperature` | `21.0` (not for circulation) |
| `next_change` | Next time the state or slot temperature changes, ISO 8601 |

Hot water, circulation and zone heating programs are also calendars
(`... Schedule`), see [Dashboard cards](dashboard-cards.md#calendar).

The **Noise Reduction Time Program** on the controller device shows when the
heat pump runs quieter (`SilentTimer_Timeslots` and `SilentTimer_{Day}{0..2}`,
newer definitions only). It is read-only.

Timer messages are not polled, since a program has up to 22 of them. They are
read once, again after ebusd restarts, after a change from Home Assistant and
every hour, so changes made in the myVAILLANT app show up within an hour.
