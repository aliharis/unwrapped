"""Terminal presentation. JSON goes to stdout alone; progress goes to stderr."""

from __future__ import annotations

import json
import os
import sys
from typing import Any

from pydantic import BaseModel
from rich.console import Console
from rich.table import Table

from unwrapped.analytics.models import (
    AlbumStat,
    ArtistStat,
    GenreReport,
    HistoryEntry,
    Overview,
    TrackStat,
)
from unwrapped.formatting import format_datetime, format_day, format_duration, format_percent
from unwrapped.services.results import DoctorCheck, ExportResult, ImportResult, SyncResult


class View:
    def __init__(self, *, quiet: bool, as_json: bool, no_color: bool) -> None:
        color = not no_color and os.environ.get("NO_COLOR") is None
        self.quiet = quiet
        self.as_json = as_json
        self.out = Console(file=sys.stdout, no_color=not color, highlight=False, soft_wrap=True)
        self.err = Console(file=sys.stderr, no_color=not color, highlight=False, soft_wrap=True)

    def json(self, payload: object) -> None:
        text = json.dumps(_plain(payload), ensure_ascii=False, indent=2)
        sys.stdout.write(text + "\n")

    def show(self, payload: object, human: Any) -> None:
        if self.as_json:
            self.json(payload)
            return
        human()

    def line(self, message: str) -> None:
        if self.as_json:
            return
        self.out.print(message)

    def note(self, message: str) -> None:
        if self.quiet or self.as_json:
            return
        self.err.print(f"[dim]{message}[/dim]")

    def error(self, message: str) -> None:
        self.err.print(f"[bold]error:[/bold] {message}")


def _plain(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def render_overview(view: View, summary: Overview) -> None:
    def human() -> None:
        if view.quiet:
            view.line(
                f"{summary.period_label}: {format_duration(summary.listening_time_ms)}, "
                f"{summary.qualified_plays} qualified plays"
            )
            return
        view.out.print(f"[bold]{summary.period_label}[/bold]  [dim]{summary.timezone}[/dim]")
        table = Table(box=None, show_header=False, pad_edge=False)
        table.add_column(style="dim")
        table.add_column()
        rows = [
            ("Listening time", format_duration(summary.listening_time_ms)),
            ("Qualified plays", f"{summary.qualified_plays:,}"),
            ("Short plays", f"{summary.short_plays:,}"),
            ("History events", f"{summary.history_events:,}"),
            ("API observations", f"{summary.unmeasured_events:,}"),
            ("Overlapping API rows", f"{summary.overlapping_events:,}"),
            ("Artists", f"{summary.unique_artists:,}"),
            ("Tracks", f"{summary.unique_tracks:,}"),
            ("Albums", f"{summary.unique_albums:,}"),
            ("Active days", f"{summary.active_days:,}"),
            ("Average per calendar day", format_duration(summary.average_daily_ms)),
            ("Average per active day", format_duration(summary.average_active_day_ms)),
            (
                "Longest streak",
                "none"
                if not summary.longest_streak_days
                else f"{summary.longest_streak_days} days "
                f"({format_day(summary.longest_streak_start)} to {format_day(summary.longest_streak_end)})",
            ),
            (
                "Most active day",
                "unknown"
                if summary.most_active_day is None
                else f"{format_day(summary.most_active_day)} · {format_duration(summary.most_active_day_ms)}",
            ),
            ("Skip rate", format_percent(summary.skip_rate)),
            ("Shuffle rate", format_percent(summary.shuffle_rate)),
            ("Completion rate", format_percent(summary.completion_rate)),
            ("Podcasts", format_duration(summary.podcast_listening_ms)),
            ("Audiobooks", format_duration(summary.audiobook_listening_ms)),
        ]
        for label, value in rows:
            table.add_row(label, value)
        view.out.print(table)
        for note in summary.notes:
            view.out.print(f"[dim]· {note}[/dim]")

    view.show(summary, human)


def render_artists(view: View, rows: list[ArtistStat]) -> None:
    _ranking(
        view,
        rows,
        ["#", "Artist", "Time", "Plays", "Tracks"],
        [
            (
                str(row.rank),
                row.artist_name or "Unknown artist",
                format_duration(row.listening_time_ms),
                str(row.qualified_plays),
                str(row.unique_tracks),
            )
            for row in rows
        ],
    )


def render_tracks(view: View, rows: list[TrackStat]) -> None:
    _ranking(
        view,
        rows,
        ["#", "Track", "Artist", "Time", "Plays"],
        [
            (
                str(row.rank),
                row.track_name,
                row.artist_name or "Unknown artist",
                format_duration(row.listening_time_ms),
                str(row.qualified_plays),
            )
            for row in rows
        ],
    )


def render_albums(view: View, rows: list[AlbumStat]) -> None:
    _ranking(
        view,
        rows,
        ["#", "Album", "Artist", "Time", "Tracks"],
        [
            (
                str(row.rank),
                row.album_name,
                row.artist_name or "Unknown artist",
                format_duration(row.listening_time_ms),
                str(row.unique_tracks),
            )
            for row in rows
        ],
    )


def render_history(view: View, rows: list[HistoryEntry]) -> None:
    def human() -> None:
        if not rows:
            view.line("No listening records in this period.")
            return
        if view.quiet:
            view.line(f"{len(rows)} records")
            return
        table = Table(box=None, pad_edge=False, header_style="bold")
        for column in ("Played", "Track", "Artist", "Time", "Source"):
            table.add_column(column)
        for row in rows:
            table.add_row(
                format_datetime(row.played_at),
                row.track_name or "—",
                row.artist_name or "—",
                format_duration(row.ms_played),
                row.source_type,
            )
        view.out.print(table)

    view.show(rows, human)


def render_genres(view: View, report: GenreReport) -> None:
    def human() -> None:
        if not report.available:
            view.line(report.reason)
            return
        _ranking(
            view,
            report.genres,
            ["#", "Genre", "Time", "Events"],
            [
                (str(row.rank), row.genre, format_duration(row.listening_time_ms), str(row.events))
                for row in report.genres
            ],
        )
        for note in report.notes:
            view.out.print(f"[dim]· {note}[/dim]")

    view.show(report, human)


def render_import(view: View, result: ImportResult) -> None:
    def human() -> None:
        verb = "Would import" if result.dry_run else "Imported"
        view.line(
            f"{verb} {result.records_inserted} plays from {result.files_read} files "
            f"({result.records_duplicate} already stored, {result.records_invalid} invalid)."
        )
        for message in result.messages:
            view.note(message)

    view.show(result, human)


def render_sync(view: View, result: SyncResult) -> None:
    def human() -> None:
        gap = " Coverage gap." if result.coverage_gap else ""
        view.line(f"{result.status}: added {result.events_added} API observations.{gap}")
        if result.message and not view.quiet:
            view.out.print(f"[dim]{result.message}[/dim]")

    view.show(result, human)


def render_export(view: View, result: ExportResult) -> None:
    if not result.paths:
        view.note(f"{result.rows} rows written to stdout.")
        return

    def human() -> None:
        view.line(f"Wrote {result.rows} rows to {', '.join(result.paths)}")

    view.show(result, human)


def render_doctor(view: View, checks: list[DoctorCheck]) -> None:
    def human() -> None:
        for check in checks:
            view.out.print(f"[bold]{check.status:4}[/bold]  {check.name:20}  {check.detail}")

    view.show(checks, human)


def _ranking(
    view: View,
    payload: object,
    headers: list[str],
    rows: list[tuple[str, ...]],
) -> None:
    def human() -> None:
        if not rows:
            view.line("No listening records in this period.")
            return
        if view.quiet:
            view.line(f"{len(rows)} rows")
            return
        table = Table(box=None, pad_edge=False, header_style="bold")
        for header in headers:
            table.add_column(header)
        for row in rows:
            table.add_row(*row)
        view.out.print(table)

    view.show(payload, human)
