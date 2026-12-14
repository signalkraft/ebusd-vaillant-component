# Dashboard cards

Each time program comes with standard Home Assistant entities, so a plain
`entities` card is enough to edit a schedule: pick a weekday, then change the
slot count and the slot times.

!!! note
    Entity IDs depend on your device names. Replace `ebusd_vaillant` with
    your device (for example `heating_vaillant_local_ebusd_controller`). Find the
    exact IDs under **Settings** >> **Devices**.

## Calendar

Each editable time program is also a calendar, for example
`calendar.ebusd_vaillant_zone_1_heating_schedule`. Open it under **Calendar** in
the sidebar, or add a calendar card, to see and edit the week at once:

```yaml
type: calendar
initial_view: listWeek
entities:
  - calendar.ebusd_vaillant_zone_1_heating_schedule
  - calendar.ebusd_vaillant_hot_water_schedule
```

- Every slot is an event that repeats every week. Slots that are the same on
  several weekdays are one series, for example `Mon, Tue, Wed, Thu`.
- **Create** an event with a weekly (or daily) repetition and pick the weekdays.
- **Edit** or **delete** an event for all events of the series: change its times
  or weekdays. Removing a weekday from the repetition removes the slot from that day.
- For heating, the temperature is part of the title: `Heating to 21.5 °C`.
- A day holds at most 3 slots, slots must not overlap, and times snap to
  10-minute steps. An event can end at midnight.
- Changes are sent to the controller right away, one message per slot of each
  changed day.

## How editing works

- Select the weekday first. The slot entities then show and edit that day.
- Slot entities beyond the slot count are unavailable. Raise **slots** to use them.
- Times snap to 10-minute steps. `24:00` is shown as `23:59`.
- Changes are collected and sent to the controller as a full day 10 seconds after
  the last edit. While a change is waiting, the entities have `pending_write: true`.

## Zone 1 (heating)

Slots have a start, end and target temperature. Entities live on the Zone device.

```yaml
type: entities
title: Zone 1 schedule
show_header_toggle: false
entities:
  - entity: sensor.ebusd_vaillant_zone_1_heating_time_program
    name: Status
  - select.ebusd_vaillant_zone_1_heating_day
  - number.ebusd_vaillant_zone_1_heating_slots
  - time.ebusd_vaillant_zone_1_heating_slot_1_start
  - time.ebusd_vaillant_zone_1_heating_slot_1_end
  - number.ebusd_vaillant_zone_1_heating_slot_1_temperature
  - time.ebusd_vaillant_zone_1_heating_slot_2_start
  - time.ebusd_vaillant_zone_1_heating_slot_2_end
  - number.ebusd_vaillant_zone_1_heating_slot_2_temperature
  - time.ebusd_vaillant_zone_1_heating_slot_3_start
  - time.ebusd_vaillant_zone_1_heating_slot_3_end
  - number.ebusd_vaillant_zone_1_heating_slot_3_temperature
```

![Zone 1 schedule card](assets/card-zone-1.png)

## Hot water (HWC)

Slots have a start and end only. The hot water temperature is not set per slot.
Entities live on the Hot Water device.

```yaml
type: entities
title: Hot water schedule
show_header_toggle: false
entities:
  - entity: sensor.ebusd_vaillant_hot_water_time_program
    name: Status
  - select.ebusd_vaillant_hot_water_time_program_day
  - number.ebusd_vaillant_hot_water_time_program_slots
  - time.ebusd_vaillant_hot_water_time_program_slot_1_start
  - time.ebusd_vaillant_hot_water_time_program_slot_1_end
  - time.ebusd_vaillant_hot_water_time_program_slot_2_start
  - time.ebusd_vaillant_hot_water_time_program_slot_2_end
  - time.ebusd_vaillant_hot_water_time_program_slot_3_start
  - time.ebusd_vaillant_hot_water_time_program_slot_3_end
```

![Hot water schedule card](assets/card-hot-water.png)

## Circulation

Same layout as hot water. Entities live on the Hot Water device.

```yaml
type: entities
title: Circulation schedule
show_header_toggle: false
entities:
  - entity: sensor.ebusd_vaillant_hot_water_circulation_time_program
    name: Status
  - select.ebusd_vaillant_hot_water_circulation_day
  - number.ebusd_vaillant_hot_water_circulation_slots
  - time.ebusd_vaillant_hot_water_circulation_slot_1_start
  - time.ebusd_vaillant_hot_water_circulation_slot_1_end
  - time.ebusd_vaillant_hot_water_circulation_slot_2_start
  - time.ebusd_vaillant_hot_water_circulation_slot_2_end
  - time.ebusd_vaillant_hot_water_circulation_slot_3_start
  - time.ebusd_vaillant_hot_water_circulation_slot_3_end
```

![Circulation schedule card](assets/card-circulation.png)

## Show only the slots in use

With the [conditional card](https://www.home-assistant.io/dashboards/conditional/),
hide slot rows that are not used on the selected day. Example for slot 3 of
circulation:

```yaml
type: conditional
conditions:
  - condition: numeric_state
    entity: number.vaillant_hot_water_circulation_slots
    above: 2
card:
  type: entities
  entities:
    - time.vaillant_hot_water_circulation_slot_3_start
    - time.vaillant_hot_water_circulation_slot_3_end
```
