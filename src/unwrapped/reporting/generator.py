"""Build one self-contained HTML report.

Plotly is imported only when a chart is needed. CSS and JavaScript are inlined.
Nothing is loaded from a network.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from importlib.resources import files
from pathlib import Path

from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup

from unwrapped.analytics.engine import (
    advanced,
    albums,
    artists,
    daily,
    genres,
    overview,
    temporal,
    tracks,
)
from unwrapped.analytics.models import Bucket
from unwrapped.exceptions import ReportError
from unwrapped.formatting import format_duration, format_percent, isoformat_utc
from unwrapped.periods import ResolvedPeriod
from unwrapped.storage.database import Database

_METHOD = [
    "Listening time is the sum of milliseconds played on imported Spotify history.",
    "A qualified play lasted at least 30 seconds. Shorter measured plays still add to the time.",
    "Spotify recently-played rows do not include a duration, so they never add listening time.",
    "An API row within 15 minutes of an imported row for the same track is marked as an overlap and excluded.",
    "Track length is never used as a substitute for listening time.",
    "Spotify top-artist and top-track lists are rankings for a Spotify time range, not counts, and are not shown here.",
    "Calendar days and hours use the time zone named on this report. Timestamps are stored in UTC.",
    "A session is a run of tracks whose timestamps are at most 30 minutes apart.",
    "A rediscovery is a track heard again after at least 180 days.",
    "Genres appear only when Spotify actually returned them for the cached artists.",
]


def generate_report(
    database: Database,
    period: ResolvedPeriod,
    *,
    output: Path,
    theme: str = "auto",
) -> Path:
    """Write the report and return its path."""

    if theme not in {"auto", "light", "dark"}:
        raise ReportError("Report theme must be auto, light, or dark.")
    with database.session() as conn:
        summary = overview(conn, period)
        artist_rows = artists(conn, period, limit=15)
        track_rows = tracks(conn, period, limit=20)
        album_rows = albums(conn, period, limit=12)
        tempo = temporal(conn, period)
        days = daily(conn, period)
        extra = advanced(conn, period)
        genre_report = genres(conn, period, limit=8)
    context = _context(
        period,
        summary,
        artist_rows,
        track_rows,
        album_rows,
        tempo,
        days,
        extra,
        genre_report,
        theme,
    )
    html = _environment().get_template("report.html.j2").render(**context)
    if re.search(
        r"""<(?:script|img|link|iframe)\b[^>]*\b(?:src|href)\s*=\s*['"]https?:""",
        html,
        flags=re.IGNORECASE,
    ):
        raise ReportError("The report renderer produced an external URL, which is not allowed.")
    destination = output.expanduser()
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(html, encoding="utf-8")
    except OSError as exc:
        raise ReportError(f"Could not write the report to {destination}: {exc}") from exc
    return destination


def _environment() -> Environment:
    environment = Environment(
        loader=PackageLoader("unwrapped.reporting", "templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.filters["tojson"] = _tojson
    return environment


def _tojson(value: object) -> Markup:
    import json

    return Markup(json.dumps(value))


def _context(
    period: ResolvedPeriod,
    summary: object,
    artist_rows: Sequence[object],
    track_rows: Sequence[object],
    album_rows: Sequence[object],
    tempo: object,
    days: list[Bucket],
    extra: object,
    genre_report: object,
    theme: str,
) -> dict[str, object]:
    from unwrapped.analytics.models import (
        Advanced,
        AlbumStat,
        ArtistStat,
        GenreReport,
        Overview,
        Temporal,
        TrackStat,
    )

    if not isinstance(summary, Overview) or not isinstance(tempo, Temporal):
        raise ReportError("Analytics returned an unexpected value.")
    if not isinstance(extra, Advanced) or not isinstance(genre_report, GenreReport):
        raise ReportError("Analytics returned an unexpected value.")
    artists_view = [row for row in artist_rows if isinstance(row, ArtistStat)]
    tracks_view = [row for row in track_rows if isinstance(row, TrackStat)]
    albums_view = [row for row in album_rows if isinstance(row, AlbumStat)]
    max_artist = max((row.listening_time_ms or 0) for row in artists_view) if artists_view else 0
    monthly = _chart(
        [bucket.key for bucket in tempo.months],
        [bucket.listening_time_ms or 0 for bucket in tempo.months],
        horizontal=False,
    )
    hourly = _chart(
        [bucket.key for bucket in tempo.hours],
        [0 if bucket.listening_time_ms is None else bucket.listening_time_ms for bucket in tempo.hours],
        horizontal=False,
    )
    charts = bool(monthly or hourly)
    initial = "" if theme == "auto" else theme
    return {
        "title": period.label,
        "timezone": period.timezone,
        "listening": format_duration(summary.listening_time_ms),
        "stats": [
            {"label": "Qualified plays", "value": f"{summary.qualified_plays:,}"},
            {"label": "Artists", "value": f"{summary.unique_artists:,}"},
            {"label": "Tracks", "value": f"{summary.unique_tracks:,}"},
            {"label": "Active days", "value": f"{summary.active_days:,}"},
        ],
        "notes": summary.notes,
        "artists": [
            {
                "rank": row.rank,
                "name": row.artist_name or "Unknown artist",
                "time": format_duration(row.listening_time_ms),
                "plays": f"{row.qualified_plays:,}",
                "width": 0 if not max_artist else round(100 * (row.listening_time_ms or 0) / max_artist),
            }
            for row in artists_view
        ],
        "tracks": [
            {
                "name": row.track_name,
                "artist": row.artist_name or "Unknown artist",
                "time": format_duration(row.listening_time_ms),
                "plays": f"{row.qualified_plays:,}",
            }
            for row in tracks_view
        ],
        "albums": [
            {
                "name": row.album_name,
                "artist": row.artist_name or "Unknown artist",
                "time": format_duration(row.listening_time_ms),
                "tracks": f"{row.unique_tracks:,}",
            }
            for row in albums_view
        ],
        "monthly_chart": Markup(monthly) if monthly else "",
        "hourly_chart": Markup(hourly) if hourly else "",
        "years": _heatmaps(days),
        "weekday": format_duration(tempo.weekday_listening_ms),
        "weekend": format_duration(tempo.weekend_listening_ms),
        "streak": _streak(summary.longest_streak_days, summary.longest_streak_start, summary.longest_streak_end),
        "sessions": _sessions(extra),
        "discovery": _discovery(extra),
        "yoy": _yoy(summary),
        "platforms": [_share(item.name, item.listening_time_ms, item.events) for item in extra.platforms],
        "countries": [_share(item.name, item.listening_time_ms, item.events) for item in extra.countries],
        "genres": [f"{row.genre} · {format_duration(row.listening_time_ms)}" for row in genre_report.genres]
        if genre_report.available
        else [],
        "genre_notes": genre_report.notes if genre_report.available else [],
        "genre_reason": "" if genre_report.available else genre_report.reason,
        "method": _METHOD + extra.notes,
        "generated": isoformat_utc(datetime.now(UTC)),
        "css": Markup(_text("assets/report.css")),
        "plotly_js": Markup(_plotly()) if charts else "",
        "theme_mode": theme,
        "initial_theme": initial,
    }


def _chart(labels: list[str], values: list[int], *, horizontal: bool) -> str:
    if not labels or not any(values):
        return ""
    import plotly.graph_objects as go

    marker = {"color": "#b64022"}
    if horizontal:
        trace = go.Bar(y=labels, x=values, orientation="h", marker=marker)
    else:
        trace = go.Bar(x=labels, y=values, marker=marker)
    figure = go.Figure(trace)
    figure.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin={"l": 48, "r": 12, "t": 12, "b": 40},
        font={"family": "ui-sans-serif, sans-serif", "color": "#1c1916"},
        height=320,
        showlegend=False,
        yaxis={"gridcolor": "#e4ddd2", "title": "milliseconds" if not horizontal else None},
        xaxis={"gridcolor": "#e4ddd2"},
    )
    fragment = figure.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )
    return str(fragment).replace("</", "<\\/")


def _plotly() -> str:
    from plotly.offline import get_plotlyjs

    return str(get_plotlyjs()).replace("</", "<\\/")


def _text(relative: str) -> str:
    path = files("unwrapped.reporting").joinpath(*relative.split("/"))
    return path.read_text(encoding="utf-8")


def _heatmaps(days: list[Bucket]) -> list[dict[str, object]]:
    values: dict[date, int] = {}
    for bucket in days:
        try:
            values[date.fromisoformat(bucket.key)] = bucket.listening_time_ms or 0
        except ValueError:
            continue
    if not values:
        return []
    positive = sorted(ms for ms in values.values() if ms > 0)
    cuts = _cuts(positive)
    years = sorted({day.year for day in values})
    grids: list[dict[str, object]] = []
    for year in years[-8:]:
        observed = [day for day in values if day.year == year]
        if not observed:
            continue
        grids.append(_year_grid(year, values, min(observed), max(observed), cuts))
    return grids


def _cuts(positive: list[int]) -> tuple[int, int, int]:
    if not positive:
        return (0, 0, 0)

    def pick(quantile: float) -> int:
        index = min(len(positive) - 1, int(quantile * (len(positive) - 1)))
        return positive[index]

    return pick(0.25), pick(0.5), pick(0.75)


def _level(ms: int, cuts: tuple[int, int, int]) -> int:
    if ms <= 0:
        return 0
    for index, cut in enumerate(cuts, start=1):
        if ms <= cut:
            return index
    return 4


def _year_grid(
    year: int,
    values: dict[date, int],
    first: date,
    last: date,
    cuts: tuple[int, int, int],
) -> dict[str, object]:
    cursor = date(year, 1, 1) - timedelta(days=date(year, 1, 1).weekday())
    end = date(year, 12, 31)
    end = end + timedelta(days=(6 - end.weekday()))
    weeks: list[list[dict[str, object]]] = []
    while cursor <= end:
        week: list[dict[str, object]] = []
        for _ in range(7):
            if cursor.year != year or cursor < first or cursor > last:
                week.append({"level": -1, "label": ""})
            else:
                ms = values.get(cursor, 0)
                week.append(
                    {
                        "level": _level(ms, cuts),
                        "label": f"{cursor.isoformat()} · {format_duration(ms)}",
                    }
                )
            cursor += timedelta(days=1)
        weeks.append(week)
    return {"year": str(year), "weeks": weeks}


def _streak(days: int, start: date | None, end: date | None) -> str:
    if not days or start is None or end is None:
        return "No listening streak in this period."
    if days == 1:
        return f"Longest streak: 1 day ({start.isoformat()})."
    return f"Longest streak: {days} days, {start.isoformat()} to {end.isoformat()}."


def _sessions(extra: object) -> str:
    from unwrapped.analytics.models import Advanced

    if not isinstance(extra, Advanced) or extra.sessions.count == 0:
        return "No listening sessions in this period."
    return (
        f"{extra.sessions.count} sessions. "
        f"Median {format_duration(extra.sessions.median_duration_ms)}, "
        f"longest {format_duration(extra.sessions.longest_duration_ms)}."
    )


def _discovery(extra: object) -> str:
    from unwrapped.analytics.models import Advanced

    if not isinstance(extra, Advanced):
        return ""
    if extra.discovery_rate is None:
        return f"{extra.artists_heard} artists in this period. Discovery rate is not defined for all time."
    return (
        f"New artists: {extra.artists_discovered} of {extra.artists_heard} "
        f"({format_percent(extra.discovery_rate)}). "
        f"Top 10 share of listening time: {format_percent(extra.top_10_share)}."
    )


def _yoy(summary: object) -> str:
    from unwrapped.analytics.models import Overview

    if not isinstance(summary, Overview) or summary.year_comparison is None:
        return ""
    comparison = summary.year_comparison
    previous = format_duration(comparison.previous_listening_ms)
    current = format_duration(comparison.current_listening_ms)
    if comparison.change_ratio is None:
        return (
            f"{comparison.previous_year} was {previous}. "
            f"This year is {current}. A ratio is omitted when the earlier year is unknown or zero."
        )
    return f"{comparison.previous_year} was {previous}. This year is {current} ({comparison.change_ratio * 100:+.1f}%)."


def _share(name: str | None, ms: int | None, events: int) -> str:
    label = name or "Unknown"
    return f"{label} · {format_duration(ms)} · {events} events"
