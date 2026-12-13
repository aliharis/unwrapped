"""CSV, JSON, and Parquet exports.

Column names are part of the public schema. CSV text cells that start with a
spreadsheet formula character are prefixed with an apostrophe. JSON and Parquet
keep the original text. Timestamps are UTC. Durations are milliseconds.
Null means unknown, not zero.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from unwrapped.analytics.engine import (
    albums,
    artists,
    daily,
    history,
    overview,
    temporal,
    tracks,
)
from unwrapped.constants import EXPORT_SCHEMA_VERSION
from unwrapped.exceptions import ExportError, UsageError
from unwrapped.formatting import isoformat_utc
from unwrapped.periods import ResolvedPeriod
from unwrapped.services.results import ExportResult
from unwrapped.storage.database import Database

DATASETS = (
    "history",
    "artists",
    "tracks",
    "albums",
    "summary",
    "daily",
    "monthly",
    "hourly",
    "all",
)
_FORMATS = ("csv", "json", "parquet")
_FILES = {
    "history": "listening_history",
    "artists": "top_artists",
    "tracks": "top_tracks",
    "albums": "top_albums",
    "summary": "listening_summary",
    "daily": "daily_listening",
    "monthly": "monthly_listening",
    "hourly": "hourly_listening",
}
_TEXT = {
    "track_name",
    "artist_name",
    "album_name",
    "track_uri",
    "source_type",
    "media_type",
    "reconciliation",
    "platform",
    "country",
    "timestamp_semantics",
    "reason_start",
    "reason_end",
    "name",
    "genre",
    "key",
    "period",
}
_FORMULA = set("=+-@\t\r")
_LIMITATIONS = [
    "Listening time counts imported history only. Spotify recently-played rows have no duration.",
    "API top lists are rankings, not play counts, and are not included in these tables.",
    "Days with no plays are omitted. Hours are a fixed 00-23 axis; an empty hour is 0.",
    "A null duration means the source did not report one. It is not an estimate.",
]


def export_dataset(
    database: Database,
    dataset: str,
    period: ResolvedPeriod,
    *,
    fmt: str,
    output: Path | None = None,
    top: int | None = None,
    by: str = "time",
) -> ExportResult:
    """Write one dataset, or every dataset when ``dataset`` is ``all``."""

    if dataset not in DATASETS:
        raise UsageError("Dataset must be one of: " + ", ".join(DATASETS) + ".")
    if fmt not in _FORMATS:
        raise UsageError("Format must be csv, json, or parquet.")
    if top is not None and dataset not in {"artists", "tracks", "albums", "all"}:
        raise UsageError("--top applies to artists, tracks, and albums.")
    if fmt == "parquet" and output is None:
        raise UsageError("Parquet cannot be written to stdout. Pass --output.")
    if dataset == "all" and output is None:
        raise UsageError("Exporting all datasets needs --output set to a directory.")
    names = [name for name in _FILES if dataset == "all" or name == dataset]
    frames = {
        name: _frame(database, name, period, top=top if name in {"artists", "tracks", "albums"} else None, by=by)
        for name in names
    }
    meta = _metadata(dataset, period)
    if output is None:
        _write_stdout(frames[dataset], fmt, meta)
        rows = len(frames[dataset][1])
        return ExportResult(dataset=dataset, format=fmt, paths=[], rows=rows)
    destination = output.expanduser()
    if dataset == "all" or (destination.exists() and destination.is_dir()):
        destination.mkdir(parents=True, exist_ok=True)
        paths = []
        total = 0
        for name, frame in frames.items():
            path = destination / f"{_FILES[name]}.{fmt}"
            _write_file(path, frame, fmt)
            total += len(frame[1])
            paths.append(str(path))
        meta_path = destination / "metadata.json"
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        paths.append(str(meta_path))
        return ExportResult(dataset=dataset, format=fmt, paths=paths, rows=total)
    if destination.suffix.lower() not in {".csv", ".json", ".parquet"}:
        destination.parent.mkdir(parents=True, exist_ok=True)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
    frame = frames[dataset]
    _write_file(destination, frame, fmt)
    sidecar = destination.with_name(destination.name + ".metadata.json")
    sidecar.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return ExportResult(
        dataset=dataset,
        format=fmt,
        paths=[str(destination), str(sidecar)],
        rows=len(frame[1]),
    )


def _frame(
    database: Database,
    dataset: str,
    period: ResolvedPeriod,
    *,
    top: int | None,
    by: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    limit = top or 50
    with database.session() as conn:
        if dataset == "history":
            rows = [_row(entry.model_dump(mode="json")) for entry in history(conn, period, limit=None, ascending=True)]
            columns = list(rows[0]) if rows else list(_history_columns())
            return columns, rows
        if dataset == "artists":
            dumped = [_row(item.model_dump(mode="json")) for item in artists(conn, period, limit=limit, by=by)]
        elif dataset == "tracks":
            dumped = [_row(item.model_dump(mode="json")) for item in tracks(conn, period, limit=limit, by=by)]
        elif dataset == "albums":
            dumped = [_row(item.model_dump(mode="json")) for item in albums(conn, period, limit=limit, by=by)]
        elif dataset == "summary":
            payload = overview(conn, period).model_dump(mode="json")
            return list(payload), [payload]
        elif dataset == "daily":
            dumped = [_row(item.model_dump(mode="json")) for item in daily(conn, period)]
        elif dataset == "monthly":
            dumped = [_row(item.model_dump(mode="json")) for item in temporal(conn, period).months]
        elif dataset == "hourly":
            dumped = [_row(item.model_dump(mode="json")) for item in temporal(conn, period).hours]
        else:
            raise UsageError(f"Unknown dataset {dataset}.")
    columns = list(dumped[0]) if dumped else _empty_columns(dataset)
    return columns, dumped


def _history_columns() -> list[str]:
    return [
        "played_at",
        "track_name",
        "artist_name",
        "album_name",
        "track_uri",
        "ms_played",
        "source_type",
        "media_type",
        "reconciliation",
        "skipped",
        "shuffle",
        "offline",
        "platform",
        "country",
        "timestamp_semantics",
        "reason_start",
        "reason_end",
    ]


def _empty_columns(dataset: str) -> list[str]:
    if dataset == "artists":
        return [
            "rank",
            "artist_name",
            "listening_time_ms",
            "qualified_plays",
            "unmeasured_plays",
            "events",
            "unique_tracks",
            "first_played_at",
            "last_played_at",
        ]
    if dataset == "tracks":
        return [
            "rank",
            "track_name",
            "artist_name",
            "album_name",
            "track_uri",
            "listening_time_ms",
            "qualified_plays",
            "unmeasured_plays",
            "events",
            "first_played_at",
            "last_played_at",
            "skip_rate",
            "completion_rate",
        ]
    if dataset == "albums":
        return [
            "rank",
            "album_name",
            "artist_name",
            "listening_time_ms",
            "qualified_plays",
            "events",
            "unique_tracks",
        ]
    return ["key", "listening_time_ms", "qualified_plays", "events"]


def _row(payload: dict[str, Any]) -> dict[str, Any]:
    converted: dict[str, Any] = {}
    for key, value in payload.items():
        if key == "notes" or isinstance(value, (dict, list)):
            converted[key] = value
            continue
        converted[key] = value
    return converted


def _metadata(dataset: str, period: ResolvedPeriod) -> dict[str, Any]:
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "generated_at": isoformat_utc(datetime.now(UTC)),
        "dataset": dataset,
        "period": {
            "label": period.label,
            "kind": period.kind,
            "start": isoformat_utc(period.start) if period.start else None,
            "end": isoformat_utc(period.end) if period.end else None,
        },
        "timezone": period.timezone,
        "duration_unit": "milliseconds",
        "timestamps": "UTC",
        "null_means": "unknown",
        "ordering": "chronological for history; rank order for artists, tracks, and albums",
        "limitations": _LIMITATIONS,
    }


def _write_stdout(
    frame: tuple[list[str], list[dict[str, Any]]],
    fmt: str,
    meta: dict[str, Any],
) -> None:
    columns, rows = frame
    if fmt == "json":
        json.dump({"metadata": meta, "records": rows}, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return
    _write_csv(sys.stdout, columns, rows, neutralise=True)


def _write_file(
    path: Path,
    frame: tuple[list[str], list[dict[str, Any]]],
    fmt: str,
) -> None:
    columns, rows = frame
    try:
        if fmt == "json":
            path.write_text(
                json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return
        if fmt == "csv":
            path.write_text(_csv_text(columns, rows), encoding="utf-8")
            return
        _write_parquet(path, columns, rows)
    except OSError as exc:
        raise ExportError(f"Could not write {path}: {exc}") from exc


def _csv_text(columns: list[str], rows: list[dict[str, Any]]) -> str:
    import io

    buffer = io.StringIO(newline="\n")
    _write_csv(buffer, columns, rows, neutralise=True)
    return buffer.getvalue()


def _write_csv(
    handle: TextIO,
    columns: list[str],
    rows: list[dict[str, Any]],
    *,
    neutralise: bool,
) -> None:
    import csv

    writer = csv.writer(handle, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row.get(column), column=column, neutralise=neutralise) for column in columns])


def _cell(value: object, *, column: str, neutralise: bool) -> object:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
        return _neutralise(text) if neutralise else text
    if (isinstance(value, str) and neutralise and column in _TEXT) or (
        isinstance(value, str) and neutralise and value[:1] in _FORMULA
    ):
        return _neutralise(value)
    return value


def _neutralise(value: str) -> str:
    if value[:1] in _FORMULA:
        return "'" + value
    return value


def _write_parquet(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    import polars as pl

    prepared: list[dict[str, Any]] = []
    for row in rows:
        item: dict[str, Any] = {}
        for column in columns:
            value = row.get(column)
            if isinstance(value, (dict, list)):
                item[column] = json.dumps(value, ensure_ascii=False)
            else:
                item[column] = value
        prepared.append(item)
    empty = pl.DataFrame({column: [] for column in columns})
    frame = pl.DataFrame(prepared) if prepared else empty
    frame = frame.select(columns) if columns else frame
    frame.write_parquet(path)
