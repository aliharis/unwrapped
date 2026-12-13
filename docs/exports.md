# Exports

```bash
unwrapped export history --format csv
unwrapped export artists --format json --top 100
unwrapped export tracks --format parquet --output ./tracks.parquet
unwrapped export all --format csv --output ./exports/
```

Datasets: `history`, `artists`, `tracks`, `albums`, `summary`, `daily`, `monthly`, `hourly`, `all`.

`--top` applies to artists, tracks, albums, and to those three tables inside `all`. The default limit is 50. History, summary, and the time series are not truncated by `--top`.

`--format` is `csv`, `json`, or `parquet`. The default is the `export.default_format` config value, or `csv`. Parquet cannot be written to stdout. `all` needs `--output` set to a directory.

The same date filters as `unwrapped stats` apply.

## Files

| Dataset | File name |
|---|---|
| history | `listening_history.csv` (or `.json`, `.parquet`) |
| artists | `top_artists.*` |
| tracks | `top_tracks.*` |
| albums | `top_albums.*` |
| summary | `listening_summary.*` |
| daily | `daily_listening.*` |
| monthly | `monthly_listening.*` |
| hourly | `hourly_listening.*` |

A directory export also writes `metadata.json`. A single file writes `filename.metadata.json` beside it. JSON on stdout is one object, `{"metadata": ..., "records": [...]}`, not a bare list. A JSON file on disk is a list of records, with the sidecar holding metadata.

Encoding is UTF-8. CSV uses LF line endings. Timestamps are ISO 8601 in UTC. Durations are milliseconds. Nested objects in a CSV or Parquet cell are JSON text. Booleans are `true` and `false`. Ordering is chronological for history and rank order for artists, tracks, and albums.

## Schema version 1

`schema_version` in the metadata is `1`. Column names below are the contract. A removed or renamed column will bump the version.

Null means unknown. It does not mean zero. An empty hour on the fixed 00–23 axis is the integer `0` when that hour had no measured time. Days with no plays are absent, not filled.

### listening_history

`played_at`, `track_name`, `artist_name`, `album_name`, `track_uri`, `ms_played`, `source_type`, `media_type`, `reconciliation`, `skipped`, `shuffle`, `offline`, `platform`, `country`, `timestamp_semantics`, `reason_start`, `reason_end`.

`source_type` is `extended_history`, `streaming_history`, or `api_recently_played`. `reconciliation` is `primary`, `api_only`, or `overlapping_api`. `ms_played` is null for API rows.

### top_artists

`rank`, `artist_name`, `listening_time_ms`, `qualified_plays`, `unmeasured_plays`, `events`, `unique_tracks`, `first_played_at`, `last_played_at`.

### top_tracks

`rank`, `track_name`, `artist_name`, `album_name`, `track_uri`, `listening_time_ms`, `qualified_plays`, `unmeasured_plays`, `events`, `first_played_at`, `last_played_at`, `skip_rate`, `completion_rate`.

### top_albums

`rank`, `album_name`, `artist_name`, `listening_time_ms`, `qualified_plays`, `events`, `unique_tracks`.

### daily, monthly, hourly

`key`, `listening_time_ms`, `qualified_plays`, `events`.

`key` is `YYYY-MM-DD`, `YYYY-MM`, or an hour `00`–`23` in the reporting time zone.

### listening_summary

One row. Fields match the overview model: `period_label`, `period_kind`, `timezone`, `period_start`, `period_end`, `listening_time_ms`, `qualified_plays`, `short_plays`, `history_events`, `unmeasured_events`, `overlapping_events`, `history_unknown_duration`, `unique_tracks`, `unique_artists`, `unique_albums`, `active_days`, `average_daily_ms`, `average_active_day_ms`, `longest_streak_days`, `longest_streak_start`, `longest_streak_end`, `most_active_day`, `most_active_day_ms`, `most_active_month`, `most_active_month_ms`, `first_played_at`, `last_played_at`, `sources`, `podcast_listening_ms`, `audiobook_listening_ms`, `skip_rate`, `shuffle_rate`, `completion_rate`, `tracked_with_duration`, `year_comparison`, `notes`.

Lists and the year comparison are JSON in CSV and Parquet.

## Metadata

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-13T18:00:00Z",
  "dataset": "history",
  "period": {"label": "2026", "kind": "year", "start": "2026-01-01T00:00:00Z", "end": "2027-01-01T00:00:00Z"},
  "timezone": "Europe/London",
  "duration_unit": "milliseconds",
  "timestamps": "UTC",
  "null_means": "unknown",
  "ordering": "chronological for history; rank order for artists, tracks, and albums",
  "limitations": []
}
```

The limitations list states that listening time is imported history only, that API top lists are not in these tables, that empty days are omitted, and that a null duration is not an estimate.

`period.start` and `period.end` are UTC instants. For all-time they are null. A year in `Europe/London` does not start at `00:00Z`.

## Spreadsheet formulas

CSV text cells that start with `=`, `+`, `-`, `@`, a tab, or a carriage return are prefixed with an apostrophe so a spreadsheet does not evaluate them. JSON and Parquet keep the original characters. Numeric columns are not prefixed.

## Python

```python
uw.export("history", format="csv", output="./history.csv", year=2026)
```

`format` is a keyword argument. The method returns an `ExportResult` and does not print.
