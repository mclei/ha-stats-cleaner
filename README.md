# Stats Cleaner for Home Assistant

**English** | [Česky](README.cs.md)

![Stats Cleaner panel](https://raw.githubusercontent.com/mclei/ha-stats-cleaner/main/docs/panel-preview.png)

A custom integration that deletes bad sensor data for a time range: state history and short- and long-term
statistics. Useful when a sensor reported nonsense for a while (temperature, wind, humidity…) and the bad
values spoil your graphs and min/max.

Home Assistant itself only lets you adjust `total` / `total_increasing` statistics (Developer tools →
Statistics), and `recorder.purge_entities` neither touches long-term statistics nor lets you pick a time range.
Stats Cleaner does both, for `measurement` sensors too.

Deletion runs as a task on the recorder thread (like the built-in purge), so Home Assistant keeps running,
and it works with SQLite, PostgreSQL and MariaDB.

Before every deletion the deleted rows are saved to a backup, which you can restore in the panel or with the
`stats_cleaner.restore_backup` action. Backups are kept for 30 days.

> ⚠️ This still edits the recorder database directly. Back up your database before first use and always start
> with a preview / `dry_run: true`.

## Installation

[![Open in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=mclei&repository=ha-stats-cleaner&category=integration)

- **Marketplace (Home Assistant 2026.11 and later):** Click the button above, or add
  `https://github.com/mclei/ha-stats-cleaner` as a custom repository (type *Integration*) in
  *Settings → Marketplace*. Install it and restart Home Assistant.
- **HACS (Home Assistant 2026.10 and older):** Add the repository as a *Custom repository* (type *Integration*),
  install it and restart Home Assistant.
- **Manually:** Copy `custom_components/stats_cleaner` to `config/custom_components/` and restart Home Assistant.

Then go to *Settings → Devices & services → Add integration → Stats Cleaner*.

## Chart panel

The chart panel is meant for occasional use, so it has no sidebar item. Open it:

- from the wizard: *Settings → Devices & services → Stats Cleaner → Configure* → link *chart panel*,
- directly at `/stats-cleaner`, e.g. `http://homeassistant.local:8123/stats-cleaner`,
- or put a button on a dashboard with the action *Navigate* to `/stats-cleaner`.

Only administrators can open it.

1. Pick a **sensor** (type its name or `entity_id`) and a period. Quick picks: 24 h, 7 days, 30 days, 1 year.
2. The chart shows the mean and the min–max band from the statistics and, for up to the last 31 days, the raw
   **state history**. The resolution is chosen automatically (5 min, 1 h, 1 day). Hover to see the values.
3. **Drag** across the chart to select the range to delete. Double-click clears the selection, *Zoom to selection*
   zooms in. You can also edit the range in the *Delete from / Delete to* fields.
4. Optionally set **thresholds** *Delete values below / above*. They show up as dashed lines, and the values that
   will be deleted are marked red. Without thresholds the whole selected range is deleted.
5. **Preview** counts the rows to delete. **Delete…** asks for confirmation, deletes the data and reloads the chart.
6. The **Backups of deleted data** card lists the backups. *Preview restore* counts what would come back,
   *Restore…* puts it back after a confirmation.

The panel does not allow deleting sum statistics (energy, meters).

## Wizard in the settings

*Settings → Devices & services → Stats Cleaner → Configure* (gear icon) opens a wizard without a chart:

1. **Selection:** Choose sensors, the period (start/end) and optionally the thresholds *Delete values above / below*.
   Without thresholds everything in the period is deleted.
2. **Preview:** For each sensor you see the number of rows to delete and the lowest and highest value in the period,
   so you can spot the nonsense right away. If nothing matches, you stay in the first step and see the value range
   to adjust the thresholds.
3. **Confirmation:** Tick *Yes, delete the data* and the data is deleted. At the end you see how many rows were
   deleted and the name of the backup.

The wizard does not allow deleting sum statistics (energy, meters). Only the action can, with `allow_sum: true`.

## Actions (automations, scripts)

In *Developer tools → Actions* pick **Stats Cleaner: Delete data in a time range**.

### Delete everything in a period

```yaml
action: stats_cleaner.delete_range
data:
  entity_id:
    - sensor.outdoor_temperature
    - sensor.wind_speed
  start_time: "2026-11-20 00:00:00"
  end_time: "2026-11-23 00:00:00"
  dry_run: true        # count first, then switch to false
```

### Delete only spikes (outside the valid range)

```yaml
action: stats_cleaner.delete_range
data:
  entity_id: sensor.wind_speed
  start_time: "2026-01-01 00:00:00"
  end_time: "2026-12-05 00:00:00"
  delete_above: 60     # m/s
  delete_below: 0
```

With *Return response* (`response_variable`) you get the number of rows found or deleted, and after a real
deletion the backup file name:

```yaml
dry_run: false
results:
  sensor.wind_speed:
    statistics: 3
    statistics_short_term: 0
    states: 0
    backup: 20261205-171500_sensor.wind_speed.jsonl.gz
```

### Backup and restore

Every real deletion first saves all deleted rows to `config/stats_cleaner_backups/` and returns the file name
(`backup`). The deletion only goes ahead if the backup was written. Backups older than 30 days are removed
automatically. They are also part of the regular Home Assistant backups, as they live in the config folder.

Restore them in the panel (*Backups of deleted data* card) or with the action:

```yaml
action: stats_cleaner.restore_backup
data:
  backup: 20261205-171500_sensor.wind_speed.jsonl.gz
  dry_run: true        # count first
```

Restore only inserts what is missing. If Home Assistant has recompiled that hour in the meantime or the state
exists again, the row is skipped and counted in `conflicts`. Restoring twice therefore duplicates nothing.

## Parameters

Only administrators may call the actions. Automations and scripts run by Home Assistant itself may call them,
other users get a permission error.

### `stats_cleaner.delete_range`

| Parameter | Default | Description |
|---|---|---|
| `entity_id` | – | One or more entities. |
| `statistic_id` | – | External statistics without an entity (`sensor:xyz`). Set at least one of `entity_id` and `statistic_id`. |
| `start_time`, `end_time` | required | Range `[start, end)`. Times without a time zone are taken in the Home Assistant time zone. |
| `delete_above`, `delete_below` | – | Delete only values above / below the threshold. For statistics the `max` / `min` of the hour or 5-minute period is compared. Thresholds must be finite numbers and, when both are set, `delete_below` < `delete_above`; otherwise the action fails and deletes nothing. |
| `include_states` | `true` | Also delete state history (table `states`). |
| `include_statistics` | `true` | Delete rows from `statistics` and `statistics_short_term`. |
| `allow_sum` | `false` | Allow deleting `total` / `total_increasing` statistics. Without it the action fails and deletes nothing. |
| `dry_run` | `false` | Delete nothing, only return the counts. Creates no backup. |

### `stats_cleaner.restore_backup`

| Parameter | Default | Description |
|---|---|---|
| `backup` | required | File name in `config/stats_cleaner_backups/`, as returned by `delete_range` or shown in the panel. |
| `dry_run` | `false` | Restore nothing, only return the counts. |

## How it works

- Every statistics row whose period overlaps the range is deleted. If the range starts at 10:30, the hour
  10:00–11:00 is deleted too, because a bad value would spoil its mean and min/max. The chart shows a gap there.
- With a threshold, only numeric states are deleted from the history; `unknown` and `unavailable` stay.
- Before states are deleted, `old_state_id` links pointing to them are cleared and the recorder is told about the
  deleted rows, so it does not link the next state to them (the built-in purge does the same).
- Statistics are not recompiled, so deleted hours stay empty. To fill them with corrected values, use a
  statistics import (for example the *homeassistant-statistics* integration from the Marketplace).

## Prevention

It is better to filter nonsense before it reaches the statistics: put a
[filter sensor](https://www.home-assistant.io/integrations/filter/) (`outlier` or `range`) on top of the sensor
and collect statistics from the filtered one.

## Tests

```bash
python3 -m pytest -q                              # deletion, backup and restore against SQLite with the recorder schema
python3 tests/ui/run_panel_demo.py                # panel in headless Chromium (needs Playwright)
```

The tests run the real `cleaner.py` against a real SQLite database with the recorder table schema
(`statistics`, `statistics_short_term`, `statistics_meta`, `states`, `states_meta`, `state_attributes`,
foreign keys on). They need neither Home Assistant nor SQLAlchemy: `tests/ha_stubs.py` contains a small
stand-in layer that builds the same SQL queries. Every test compares the whole database before and after and
checks that exactly the expected rows disappeared and nothing else changed.

The full specification (in Czech): [docs/ZADANI.md](docs/ZADANI.md).

## License

[MIT](LICENSE)
