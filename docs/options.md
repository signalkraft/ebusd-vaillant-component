---
hide:
  - toc
---

# Options

Configuration options available for the ebusd Vaillant integration.

| Option Name | Description | Default Value |
|---|---|---|
| `away_mode_duration` | Number of days the away mode lasts when activated | `7` |
| `quick_veto_duration` | Number of hours the quick veto lasts when triggered | `3` |
| `max_zones` | Limits how many zone entities are created | `4` |
| `prime_poll_values` | Tries to request typical MQTT topic names to be able to show values immediately on startup. If disabled, entities become available as MQTT values are published | `on` |
| `zones_with_temp_only` | When enabled (default), only create climate entities for zones that report a current temperature. When disabled, create entities for all zones up to the configured maximum. | `on` |
| `cooling` | Whether heating zones offer cooling. `auto` detects it from the system (`Hc{n}CoolingEnabled`, `ActiveCoolingEnabled`, `YieldCooling`, `SetMode.releasecooling`, `cool_*` status codes); `enabled`/`disabled` override the detection | `auto` |
