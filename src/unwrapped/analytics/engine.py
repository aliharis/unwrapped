"""DuckDB analytics over local listening events.

Listening time is the sum of measured ``ms_played`` on imported history.
API observations never contribute duration. Overlapping API rows are excluded
so a play that also exists in an export is not counted twice.
"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from unwrapped.analytics.models import (
    Advanced,
    AlbumStat,
    ArtistStat,
    Bucket,
    FavouriteYear,
    GenreReport,
    GenreStat,
    HistoryEntry,
    NamedShare,
    Overview,
    Rediscovery,
    SessionSummary,
    Temporal,
    TrackStat,
    YearComparison,
)
from unwrapped.constants import (
    HISTORY_SOURCES,
    MEDIA_AUDIOBOOK,
    MEDIA_EPISODE,
    MEDIA_TRACK,
    QUALIFIED_PLAY_MS,
    RECONCILE_OVERLAP,
    REDISCOVERY_DAYS,
    SESSION_GAP_SECONDS,
    SOURCE_API_RECENT,
    SOURCE_LEGACY,
)
from unwrapped.exceptions import DatabaseError, UsageError
from unwrapped.names import name_key
from unwrapped.periods import ResolvedPeriod, calendar_days, local_date

_MUSIC = f"""
provider_id = 'spotify'
AND media_type = '{MEDIA_TRACK}'
AND reconciliation <> '{RECONCILE_OVERLAP}'
"""
_HISTORY = f"source_type IN ('{HISTORY_SOURCES[0]}', '{HISTORY_SOURCES[1]}')"
_MEASURED = f"{_HISTORY} AND ms_played IS NOT NULL"
_ORDERS = {
    "time": "COALESCE(listening_ms, -1) DESC, plays DESC, label ASC NULLS LAST",
    "plays": "plays DESC, COALESCE(listening_ms, -1) DESC, label ASC NULLS LAST",
}


def overview(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> Overview:
    where, params = _music_where(period)
    row = _one(
        conn,
        f"""
        SELECT
            COUNT(*) FILTER (WHERE {_HISTORY}) AS history_events,
            COUNT(*) FILTER (WHERE source_type = '{SOURCE_API_RECENT}') AS unmeasured_events,
            COUNT(*) FILTER (WHERE {_MEASURED}) AS measured_events,
            SUM(ms_played) FILTER (WHERE {_MEASURED}) AS listening_ms,
            COUNT(*) FILTER (WHERE {_HISTORY} AND ms_played >= {QUALIFIED_PLAY_MS}) AS qualified_plays,
            COUNT(*) FILTER (
                WHERE {_HISTORY} AND ms_played IS NOT NULL AND ms_played < {QUALIFIED_PLAY_MS}
            ) AS short_plays,
            COUNT(*) FILTER (WHERE {_HISTORY} AND ms_played IS NULL) AS history_unknown,
            COUNT(DISTINCT CASE
                WHEN track_name IS NULL THEN NULL
                ELSE lower(trim(track_name)) || '|' || lower(trim(coalesce(artist_name, '')))
            END) AS unique_tracks,
            COUNT(DISTINCT CASE WHEN artist_name IS NULL THEN NULL ELSE lower(trim(artist_name)) END)
                AS unique_artists,
            COUNT(DISTINCT CASE
                WHEN album_name IS NULL THEN NULL
                ELSE lower(trim(album_name)) || '|' || lower(trim(coalesce(artist_name, '')))
            END) AS unique_albums,
            MIN(played_at) AS first_at,
            MAX(played_at) AS last_at,
            AVG(CASE
                WHEN NOT ({_HISTORY}) OR skipped IS NULL THEN NULL
                WHEN skipped THEN 1.0 ELSE 0.0
            END) AS skip_rate,
            AVG(CASE
                WHEN NOT ({_HISTORY}) OR shuffle IS NULL THEN NULL
                WHEN shuffle THEN 1.0 ELSE 0.0
            END) AS shuffle_rate
        FROM listening_events
        WHERE {where}
        """,
        params,
    )
    overlap = _scalar(
        conn,
        f"""
        SELECT COUNT(*) FROM listening_events
        WHERE provider_id = 'spotify'
          AND media_type = '{MEDIA_TRACK}'
          AND reconciliation = '{RECONCILE_OVERLAP}'
          {_bounds_sql(period)}
        """,
        _bound_params(period),
    )
    podcast_ms = _media_ms(conn, period, MEDIA_EPISODE)
    audiobook_ms = _media_ms(conn, period, MEDIA_AUDIOBOOK)
    sources = [
        str(item[0])
        for item in conn.execute(
            f"""
            SELECT DISTINCT source_type FROM listening_events
            WHERE {where}
            ORDER BY 1
            """,
            params,
        ).fetchall()
    ]
    listening_ms = _int(row[3]) if _int(row[2]) else None
    first_at = _dt(row[10])
    last_at = _dt(row[11])
    active = _active_days(conn, period)
    streak = _streak(conn, period)
    busiest_day = _busiest_day(conn, period)
    busiest_month = _busiest_month(conn, period)
    completion_rate, tracked = _completion(conn, period)
    zone = period.timezone
    first_day = local_date(first_at, zone) if first_at else None
    last_day = local_date(last_at, zone) if last_at else None
    span = calendar_days(period, first_day, last_day)
    comparison = _year_comparison(conn, period, listening_ms)
    notes = _overview_notes(
        history_events=_int(row[0]) or 0,
        unmeasured=_int(row[1]) or 0,
        overlapping=_int(overlap) or 0,
        sources=sources,
        listening_ms=listening_ms,
    )
    return Overview(
        period_label=period.label,
        period_kind=period.kind,
        timezone=zone,
        period_start=period.start,
        period_end=period.end,
        listening_time_ms=listening_ms,
        qualified_plays=_int(row[4]) or 0,
        short_plays=_int(row[5]) or 0,
        history_events=_int(row[0]) or 0,
        unmeasured_events=_int(row[1]) or 0,
        overlapping_events=_int(overlap) or 0,
        history_unknown_duration=_int(row[6]) or 0,
        unique_tracks=_int(row[7]) or 0,
        unique_artists=_int(row[8]) or 0,
        unique_albums=_int(row[9]) or 0,
        active_days=active,
        average_daily_ms=_average(listening_ms, span),
        average_active_day_ms=_average(listening_ms, active),
        longest_streak_days=streak[0],
        longest_streak_start=streak[1],
        longest_streak_end=streak[2],
        most_active_day=busiest_day[0],
        most_active_day_ms=busiest_day[1],
        most_active_month=busiest_month[0],
        most_active_month_ms=busiest_month[1],
        first_played_at=first_at,
        last_played_at=last_at,
        sources=sources,
        podcast_listening_ms=podcast_ms,
        audiobook_listening_ms=audiobook_ms,
        skip_rate=_float(row[12]),
        shuffle_rate=_float(row[13]),
        completion_rate=completion_rate,
        tracked_with_duration=tracked,
        year_comparison=comparison,
        notes=notes,
    )


def artists(
    conn: duckdb.DuckDBPyConnection,
    period: ResolvedPeriod,
    *,
    limit: int = 20,
    by: str = "time",
) -> list[ArtistStat]:
    order = _order(by)
    where, params = _music_where(period)
    rows = conn.execute(
        f"""
        SELECT label, listening_ms, qualified_plays, unmeasured_plays, events,
               unique_tracks, first_at, last_at
        FROM (
            SELECT
                arg_max(artist_name, played_at) AS label,
                SUM(ms_played) FILTER (WHERE {_MEASURED}) AS listening_ms,
                COUNT(*) FILTER (
                    WHERE {_HISTORY} AND ms_played >= {QUALIFIED_PLAY_MS}
                ) AS qualified_plays,
                COUNT(*) FILTER (WHERE source_type = '{SOURCE_API_RECENT}') AS unmeasured_plays,
                COUNT(*) AS events,
                COUNT(DISTINCT CASE
                    WHEN track_name IS NULL THEN NULL ELSE lower(trim(track_name))
                END) AS unique_tracks,
                MIN(played_at) AS first_at,
                MAX(played_at) AS last_at,
                COUNT(*) FILTER (
                    WHERE {_HISTORY} AND ms_played >= {QUALIFIED_PLAY_MS}
                ) + COUNT(*) FILTER (WHERE source_type = '{SOURCE_API_RECENT}') AS plays
            FROM listening_events
            WHERE {where}
            GROUP BY lower(trim(coalesce(artist_name, '')))
        ) ranked
        ORDER BY {order}
        LIMIT ?
        """,
        [*params, _limit(limit)],
    ).fetchall()
    return [
        ArtistStat(
            rank=index,
            artist_name=_str(row[0]),
            listening_time_ms=_int(row[1]),
            qualified_plays=_int(row[2]) or 0,
            unmeasured_plays=_int(row[3]) or 0,
            events=_int(row[4]) or 0,
            unique_tracks=_int(row[5]) or 0,
            first_played_at=_dt(row[6]),
            last_played_at=_dt(row[7]),
        )
        for index, row in enumerate(rows, start=1)
    ]


def tracks(
    conn: duckdb.DuckDBPyConnection,
    period: ResolvedPeriod,
    *,
    limit: int = 50,
    by: str = "time",
) -> list[TrackStat]:
    order = _order(by)
    where, params = _music_where(period)
    rows = conn.execute(
        f"""
        SELECT label, artist_name, album_name, track_uri, listening_ms, qualified_plays,
               unmeasured_plays, events, first_at, last_at, skip_rate, completion_rate
        FROM (
            SELECT
                arg_max(track_name, played_at) AS label,
                arg_max(artist_name, played_at) AS artist_name,
                arg_max(album_name, played_at) AS album_name,
                arg_max(track_uri, played_at) AS track_uri,
                SUM(ms_played) FILTER (WHERE {_MEASURED}) AS listening_ms,
                COUNT(*) FILTER (
                    WHERE {_HISTORY} AND ms_played >= {QUALIFIED_PLAY_MS}
                ) AS qualified_plays,
                COUNT(*) FILTER (WHERE source_type = '{SOURCE_API_RECENT}') AS unmeasured_plays,
                COUNT(*) AS events,
                MIN(played_at) AS first_at,
                MAX(played_at) AS last_at,
                AVG(CASE
                    WHEN NOT ({_HISTORY}) OR skipped IS NULL THEN NULL
                    WHEN skipped THEN 1.0 ELSE 0.0
                END) AS skip_rate,
                AVG(CASE
                    WHEN NOT ({_HISTORY}) OR ms_played IS NULL THEN NULL
                    WHEN duration_ms IS NULL OR duration_ms <= 0 THEN NULL
                    WHEN ms_played >= duration_ms * 0.8 THEN 1.0
                    ELSE 0.0
                END) AS completion_rate,
                COUNT(*) FILTER (
                    WHERE {_HISTORY} AND ms_played >= {QUALIFIED_PLAY_MS}
                ) + COUNT(*) FILTER (WHERE source_type = '{SOURCE_API_RECENT}') AS plays
            FROM (
                SELECT events.*, TRY_CAST(json_extract(cache.payload, '$.duration_ms') AS DOUBLE)
                    AS duration_ms
                FROM listening_events AS events
                LEFT JOIN metadata_cache AS cache
                  ON cache.cache_key = events.track_uri
                 AND cache.expires_at > current_timestamp
                WHERE {where}
            ) enriched
            WHERE track_name IS NOT NULL
            GROUP BY lower(trim(track_name)), lower(trim(coalesce(artist_name, '')))
        ) ranked
        ORDER BY {order}
        LIMIT ?
        """,
        [*params, _limit(limit)],
    ).fetchall()
    return [
        TrackStat(
            rank=index,
            track_name=str(row[0]),
            artist_name=_str(row[1]),
            album_name=_str(row[2]),
            track_uri=_str(row[3]),
            listening_time_ms=_int(row[4]),
            qualified_plays=_int(row[5]) or 0,
            unmeasured_plays=_int(row[6]) or 0,
            events=_int(row[7]) or 0,
            first_played_at=_dt(row[8]),
            last_played_at=_dt(row[9]),
            skip_rate=_float(row[10]),
            completion_rate=_float(row[11]),
        )
        for index, row in enumerate(rows, start=1)
        if row[0] is not None
    ]


def albums(
    conn: duckdb.DuckDBPyConnection,
    period: ResolvedPeriod,
    *,
    limit: int = 20,
    by: str = "time",
) -> list[AlbumStat]:
    order = _order(by)
    where, params = _music_where(period)
    rows = conn.execute(
        f"""
        SELECT label, artist_name, listening_ms, qualified_plays, events, unique_tracks
        FROM (
            SELECT
                arg_max(album_name, played_at) AS label,
                arg_max(artist_name, played_at) AS artist_name,
                SUM(ms_played) FILTER (WHERE {_MEASURED}) AS listening_ms,
                COUNT(*) FILTER (
                    WHERE {_HISTORY} AND ms_played >= {QUALIFIED_PLAY_MS}
                ) AS qualified_plays,
                COUNT(*) AS events,
                COUNT(DISTINCT lower(trim(track_name))) AS unique_tracks,
                COUNT(*) FILTER (
                    WHERE {_HISTORY} AND ms_played >= {QUALIFIED_PLAY_MS}
                ) + COUNT(*) FILTER (WHERE source_type = '{SOURCE_API_RECENT}') AS plays
            FROM listening_events
            WHERE {where} AND album_name IS NOT NULL
            GROUP BY lower(trim(album_name)), lower(trim(coalesce(artist_name, '')))
        ) ranked
        ORDER BY {order}
        LIMIT ?
        """,
        [*params, _limit(limit)],
    ).fetchall()
    return [
        AlbumStat(
            rank=index,
            album_name=str(row[0]),
            artist_name=_str(row[1]),
            listening_time_ms=_int(row[2]),
            qualified_plays=_int(row[3]) or 0,
            events=_int(row[4]) or 0,
            unique_tracks=_int(row[5]) or 0,
        )
        for index, row in enumerate(rows, start=1)
        if row[0] is not None
    ]


def history(
    conn: duckdb.DuckDBPyConnection,
    period: ResolvedPeriod,
    *,
    limit: int | None = 100,
    media_type: str = MEDIA_TRACK,
    ascending: bool = False,
) -> list[HistoryEntry]:
    if media_type not in {MEDIA_TRACK, MEDIA_EPISODE, MEDIA_AUDIOBOOK}:
        raise UsageError("Media type must be track, episode, or audiobook.")
    bounds, params = _bounds(period)
    direction = "ASC" if ascending else "DESC"
    limit_sql = ""
    query_params: list[Any] = [media_type, *params]
    if limit is not None:
        limit_sql = "LIMIT ?"
        query_params.append(_limit(limit, maximum=100_000))
    rows = conn.execute(
        f"""
        SELECT played_at, track_name, artist_name, album_name, track_uri, ms_played,
               source_type, media_type, reconciliation, skipped, shuffle, offline,
               platform, country, timestamp_semantics, reason_start, reason_end
        FROM listening_events
        WHERE provider_id = 'spotify'
          AND media_type = ?
          AND reconciliation <> '{RECONCILE_OVERLAP}'
          {bounds}
        ORDER BY played_at {direction}, id {direction}
        {limit_sql}
        """,
        query_params,
    ).fetchall()
    entries: list[HistoryEntry] = []
    for row in rows:
        played = _dt(row[0])
        if played is None:
            continue
        entries.append(
            HistoryEntry(
                played_at=played,
                track_name=_str(row[1]),
                artist_name=_str(row[2]),
                album_name=_str(row[3]),
                track_uri=_str(row[4]),
                ms_played=_int(row[5]),
                source_type=str(row[6]),
                media_type=str(row[7]),
                reconciliation=str(row[8]),
                skipped=_bool(row[9]),
                shuffle=_bool(row[10]),
                offline=_bool(row[11]),
                platform=_str(row[12]),
                country=_str(row[13]),
                timestamp_semantics=_str(row[14]),
                reason_start=_str(row[15]),
                reason_end=_str(row[16]),
            )
        )
    return entries


def temporal(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> Temporal:
    hours = _fill_keys(
        _buckets(
            conn,
            period,
            "lpad(CAST(hour(timezone(?, played_at)) AS VARCHAR), 2, '0')",
            leading_tz=True,
        ),
        [f"{hour:02d}" for hour in range(24)],
    )
    weekdays = _fill_keys(
        _buckets(
            conn,
            period,
            "CAST(isodow(timezone(?, played_at)) AS VARCHAR)",
            leading_tz=True,
        ),
        [str(day) for day in range(1, 8)],
    )
    month_keys = _month_keys(conn, period)
    months = _fill_keys(
        _buckets(conn, period, "strftime(timezone(?, played_at), '%Y-%m')", leading_tz=True),
        month_keys,
    )
    year_rows = _buckets(conn, period, "strftime(timezone(?, played_at), '%Y')", leading_tz=True)
    weekday_ms, weekend_ms = _week_split(conn, period)
    return Temporal(
        hours=hours,
        weekdays=weekdays,
        months=months,
        years=year_rows,
        weekday_listening_ms=weekday_ms,
        weekend_listening_ms=weekend_ms,
    )


def advanced(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> Advanced:
    heard, discovered, rate = _discovery(conn, period)
    shares = _artist_shares(conn, period)
    top_10, hhi = _concentration(shares)
    return Advanced(
        sessions=_sessions(conn, period),
        discovery_rate=rate,
        artists_discovered=discovered,
        artists_heard=heard,
        top_10_share=top_10,
        artist_concentration_hhi=hhi,
        rediscoveries=_rediscoveries(conn, period),
        favourites_by_year=_favourites(conn, period),
        platforms=_named(conn, period, "platform"),
        countries=_named(conn, period, "country"),
        notes=[
            "A session is a run of tracks whose recorded timestamps are at most 30 minutes apart.",
            "Listening time for an artist with featured credits is attributed entirely to the "
            "album artist stored in the export. It is not split across contributors.",
            "Artist concentration is the Herfindahl-Hirschman index of measured listening-time "
            "shares, from 0 toward 1 as listening focuses on fewer artists.",
            "A rediscovery is a track played again after at least 180 days.",
        ],
    )


def daily(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> list[Bucket]:
    """Days that contain plays. Days with no records are omitted, not filled with zero."""

    return _buckets(
        conn,
        period,
        "strftime(timezone(?, played_at), '%Y-%m-%d')",
        leading_tz=True,
    )


def genres(
    conn: duckdb.DuckDBPyConnection,
    period: ResolvedPeriod,
    *,
    limit: int = 10,
) -> GenreReport:
    reason = (
        "Spotify streaming-history files do not include genres, and Personal-tier "
        "Web API apps usually receive artist objects without a genres field. "
        "Unwrapped only reports genres when Spotify actually returned them."
    )
    cached = conn.execute(
        """
        SELECT payload FROM metadata_cache
        WHERE kind = 'artist' AND expires_at > current_timestamp
        """
    ).fetchall()
    by_artist: dict[str, list[str]] = {}
    available = False
    for (payload,) in cached:
        try:
            parsed = json.loads(str(payload))
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            continue
        if parsed.get("genres_available") is True:
            available = True
            tags = parsed.get("genres")
            artist = parsed.get("name")
            if isinstance(artist, str) and isinstance(tags, list):
                cleaned = [str(tag) for tag in tags if isinstance(tag, str) and tag.strip()]
                if cleaned:
                    by_artist[name_key(artist)] = cleaned
    if not available:
        return GenreReport(available=False, reason=reason, notes=[reason])
    where, params = _music_where(period)
    events = conn.execute(
        f"""
        SELECT artist_name, ms_played, source_type
        FROM listening_events
        WHERE {where} AND artist_name IS NOT NULL
        """,
        params,
    ).fetchall()
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    heard: set[str] = set()
    tagged: set[str] = set()
    for artist_name, ms_played, source_type in events:
        key = name_key(_str(artist_name))
        heard.add(key)
        tags = by_artist.get(key)
        if not tags:
            continue
        tagged.add(key)
        measured = source_type in HISTORY_SOURCES and ms_played is not None
        for tag in tags:
            if measured:
                totals[tag][0] += int(ms_played)
            totals[tag][1] += 1
    ranked = sorted(totals.items(), key=lambda item: (-item[1][0], -item[1][1], item[0]))
    stats = [
        GenreStat(rank=index, genre=genre, listening_time_ms=values[0], events=values[1])
        for index, (genre, values) in enumerate(ranked[: _limit(limit)], start=1)
    ]
    note = (
        f"Genre tags were available for {len(tagged)} of {len(heard)} artists in this period. "
        "A play is counted toward every tag on that artist, so shares can exceed 100%."
    )
    return GenreReport(
        available=True,
        reason="",
        coverage_artists=len(heard),
        artists_with_genres=len(tagged),
        genres=stats,
        notes=[note],
    )


def _music_where(period: ResolvedPeriod) -> tuple[str, list[Any]]:
    bounds, params = _bounds(period)
    return f"{_MUSIC} {bounds}", params


def _bounds(period: ResolvedPeriod) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if period.start is not None:
        clauses.append("played_at >= ?")
        params.append(period.start)
    if period.end is not None:
        clauses.append("played_at < ?")
        params.append(period.end)
    if not clauses:
        return "", params
    return "AND " + " AND ".join(clauses), params


def _bounds_sql(period: ResolvedPeriod) -> str:
    return _bounds(period)[0]


def _bound_params(period: ResolvedPeriod) -> list[Any]:
    return _bounds(period)[1]


def _order(by: str) -> str:
    try:
        return _ORDERS[by]
    except KeyError as exc:
        raise UsageError("--by must be time or plays.") from exc


def _limit(value: int, *, maximum: int = 500) -> int:
    if value < 1 or value > maximum:
        raise UsageError(f"Limit must be between 1 and {maximum}.")
    return value


def _one(conn: duckdb.DuckDBPyConnection, sql: str, params: list[Any]) -> tuple[Any, ...]:
    row = conn.execute(sql, params).fetchone()
    if row is None:
        raise DatabaseError("The analytics query returned no row.")
    return tuple(row)


def _scalar(conn: duckdb.DuckDBPyConnection, sql: str, params: list[Any]) -> Any:
    return _one(conn, sql, params)[0]


def _media_ms(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod, media_type: str) -> int | None:
    bounds, params = _bounds(period)
    value = _scalar(
        conn,
        f"""
        SELECT SUM(ms_played) FROM listening_events
        WHERE provider_id = 'spotify'
          AND media_type = ?
          AND reconciliation <> '{RECONCILE_OVERLAP}'
          AND {_MEASURED}
          {bounds}
        """,
        [media_type, *params],
    )
    count = _scalar(
        conn,
        f"""
        SELECT COUNT(*) FROM listening_events
        WHERE provider_id = 'spotify'
          AND media_type = ?
          AND reconciliation <> '{RECONCILE_OVERLAP}'
          AND {_MEASURED}
          {bounds}
        """,
        [media_type, *params],
    )
    if not _int(count):
        return None
    return _int(value) or 0


def _active_days(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> int:
    where, params = _music_where(period)
    value = _scalar(
        conn,
        f"""
        SELECT COUNT(DISTINCT CAST(timezone(?, played_at) AS DATE))
        FROM listening_events
        WHERE {where}
        """,
        [period.timezone, *params],
    )
    return _int(value) or 0


def _streak(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> tuple[int, date | None, date | None]:
    where, params = _music_where(period)
    row = conn.execute(
        f"""
        WITH days AS (
            SELECT DISTINCT CAST(timezone(?, played_at) AS DATE) AS day
            FROM listening_events
            WHERE {where}
        ),
        islands AS (
            SELECT
                day,
                day - CAST(row_number() OVER (ORDER BY day) AS INTEGER) AS grp
            FROM days
        )
        SELECT MIN(day), MAX(day), COUNT(*)
        FROM islands
        GROUP BY grp
        ORDER BY COUNT(*) DESC, MAX(day) DESC
        LIMIT 1
        """,
        [period.timezone, *params],
    ).fetchone()
    if row is None:
        return 0, None, None
    return _int(row[2]) or 0, _date(row[0]), _date(row[1])


def _busiest_day(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> tuple[date | None, int | None]:
    where, params = _music_where(period)
    row = conn.execute(
        f"""
        SELECT CAST(timezone(?, played_at) AS DATE) AS day,
               SUM(ms_played) FILTER (WHERE {_MEASURED}) AS ms
        FROM listening_events
        WHERE {where}
        GROUP BY 1
        ORDER BY COALESCE(ms, -1) DESC, day ASC
        LIMIT 1
        """,
        [period.timezone, *params],
    ).fetchone()
    if row is None:
        return None, None
    return _date(row[0]), _int(row[1])


def _busiest_month(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> tuple[str | None, int | None]:
    where, params = _music_where(period)
    row = conn.execute(
        f"""
        SELECT strftime(timezone(?, played_at), '%Y-%m') AS month,
               SUM(ms_played) FILTER (WHERE {_MEASURED}) AS ms
        FROM listening_events
        WHERE {where}
        GROUP BY 1
        ORDER BY COALESCE(ms, -1) DESC, month ASC
        LIMIT 1
        """,
        [period.timezone, *params],
    ).fetchone()
    if row is None or row[0] is None:
        return None, None
    return str(row[0]), _int(row[1])


def _completion(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> tuple[float | None, int]:
    where, params = _music_where(period)
    row = _one(
        conn,
        f"""
        SELECT
            AVG(CASE
                WHEN NOT ({_HISTORY}) OR events.ms_played IS NULL THEN NULL
                WHEN duration_ms IS NULL OR duration_ms <= 0 THEN NULL
                WHEN events.ms_played >= duration_ms * 0.8 THEN 1.0
                ELSE 0.0
            END) AS completion_rate,
            COUNT(*) FILTER (
                WHERE {_HISTORY}
                  AND events.ms_played IS NOT NULL
                  AND duration_ms IS NOT NULL
                  AND duration_ms > 0
            ) AS tracked
        FROM (
            SELECT events.*, TRY_CAST(json_extract(cache.payload, '$.duration_ms') AS DOUBLE)
                AS duration_ms
            FROM listening_events AS events
            LEFT JOIN metadata_cache AS cache
              ON cache.cache_key = events.track_uri
             AND cache.expires_at > current_timestamp
            WHERE {where}
        ) events
        """,
        params,
    )
    return _float(row[0]), _int(row[1]) or 0


def _year_comparison(
    conn: duckdb.DuckDBPyConnection,
    period: ResolvedPeriod,
    current_ms: int | None,
) -> YearComparison | None:
    if period.kind != "year" or period.start is None:
        return None
    year = period.start.astimezone(ZoneInfo(period.timezone)).year
    previous = year - 1
    zone = ZoneInfo(period.timezone)
    start = datetime(previous, 1, 1, tzinfo=zone).astimezone(UTC)
    end = datetime(year, 1, 1, tzinfo=zone).astimezone(UTC)
    value = _scalar(
        conn,
        f"""
        SELECT SUM(ms_played) FILTER (WHERE {_MEASURED})
        FROM listening_events
        WHERE {_MUSIC} AND played_at >= ? AND played_at < ?
        """,
        [start, end],
    )
    measured = _scalar(
        conn,
        f"""
        SELECT COUNT(*) FROM listening_events
        WHERE {_MUSIC} AND {_MEASURED} AND played_at >= ? AND played_at < ?
        """,
        [start, end],
    )
    previous_ms = _int(value) if _int(measured) else None
    ratio = None
    if current_ms is not None and previous_ms not in (None, 0):
        ratio = (current_ms - previous_ms) / previous_ms
    return YearComparison(
        previous_year=previous,
        previous_listening_ms=previous_ms,
        current_listening_ms=current_ms,
        change_ratio=ratio,
    )


def _buckets(
    conn: duckdb.DuckDBPyConnection,
    period: ResolvedPeriod,
    expression: str,
    *,
    leading_tz: bool,
) -> list[Bucket]:
    where, params = _music_where(period)
    query_params: list[Any] = [period.timezone, *params] if leading_tz else params
    rows = conn.execute(
        f"""
        SELECT {expression} AS bucket,
               SUM(ms_played) FILTER (WHERE {_MEASURED}) AS ms,
               COUNT(*) FILTER (
                   WHERE {_HISTORY} AND ms_played >= {QUALIFIED_PLAY_MS}
               ) AS plays,
               COUNT(*) AS events,
               COUNT(*) FILTER (WHERE {_MEASURED}) AS measured_events
        FROM listening_events
        WHERE {where}
        GROUP BY 1
        ORDER BY 1
        """,
        query_params,
    ).fetchall()
    buckets: list[Bucket] = []
    for row in rows:
        if row[0] is None:
            continue
        measured = _int(row[4]) or 0
        buckets.append(
            Bucket(
                key=str(row[0]),
                listening_time_ms=_int(row[1]) if measured else None,
                qualified_plays=_int(row[2]) or 0,
                events=_int(row[3]) or 0,
            )
        )
    return buckets


def _fill_keys(rows: list[Bucket], keys: list[str]) -> list[Bucket]:
    found = {row.key: row for row in rows}
    filled: list[Bucket] = []
    for key in keys:
        filled.append(found.get(key, Bucket(key=key, listening_time_ms=0, qualified_plays=0, events=0)))
    return filled


def _month_keys(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> list[str]:
    zone = ZoneInfo(period.timezone)
    if period.start is not None and period.end is not None:
        start = period.start.astimezone(zone).date()
        end = (period.end.astimezone(zone) - timedelta(microseconds=1)).date()
        return _months_between(start, end)
    where, params = _music_where(period)
    row = conn.execute(
        f"""
        SELECT MIN(CAST(timezone(?, played_at) AS DATE)),
               MAX(CAST(timezone(?, played_at) AS DATE))
        FROM listening_events
        WHERE {where}
        """,
        [period.timezone, period.timezone, *params],
    ).fetchone()
    if row is None or row[0] is None or row[1] is None:
        return []
    first = _date(row[0])
    last = _date(row[1])
    if first is None or last is None:
        return []
    return _months_between(first, last)


def _months_between(start: date, end: date) -> list[str]:
    if end < start:
        return []
    months: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append(f"{year:04d}-{month:02d}")
        if month == 12:
            year += 1
            month = 1
        else:
            month += 1
    return months


def _week_split(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> tuple[int | None, int | None]:
    where, params = _music_where(period)
    rows = conn.execute(
        f"""
        SELECT CASE WHEN isodow(timezone(?, played_at)) >= 6 THEN 'weekend' ELSE 'weekday' END,
               SUM(ms_played) FILTER (WHERE {_MEASURED}) AS ms,
               COUNT(*) FILTER (WHERE {_MEASURED}) AS measured
        FROM listening_events
        WHERE {where}
        GROUP BY 1
        """,
        [period.timezone, *params],
    ).fetchall()
    found: dict[str, int | None] = {"weekday": None, "weekend": None}
    any_measured = False
    for key, ms, measured in rows:
        if _int(measured):
            any_measured = True
            found[str(key)] = _int(ms) or 0
    if not any_measured:
        return None, None
    return found["weekday"] or 0, found["weekend"] or 0


def _sessions(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> SessionSummary:
    where, params = _music_where(period)
    rows = conn.execute(
        f"""
        SELECT played_at, ms_played
        FROM listening_events
        WHERE {where}
        ORDER BY played_at, id
        """,
        params,
    ).fetchall()
    if not rows:
        return SessionSummary(count=0, median_duration_ms=None, longest_duration_ms=None)
    gap = timedelta(seconds=SESSION_GAP_SECONDS)
    groups: list[list[tuple[datetime, int | None]]] = []
    for raw_at, raw_ms in rows:
        moment = _dt(raw_at)
        if moment is None:
            continue
        if not groups or moment - groups[-1][-1][0] > gap:
            groups.append([])
        groups[-1].append((moment, _int(raw_ms)))
    durations: list[int] = []
    for group in groups:
        start = group[0][0]
        end = group[-1][0]
        first_ms = group[0][1]
        if len(group) == 1 and first_ms is None:
            continue
        durations.append(int((end - start).total_seconds() * 1000) + (first_ms or 0))
    if not durations:
        return SessionSummary(count=len(groups), median_duration_ms=None, longest_duration_ms=None)
    return SessionSummary(
        count=len(groups),
        median_duration_ms=round(statistics.median(durations)),
        longest_duration_ms=max(durations),
    )


def _discovery(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> tuple[int, int, float | None]:
    if period.kind == "all_time":
        where, params = _music_where(period)
        heard = _scalar(
            conn,
            f"""
            SELECT COUNT(DISTINCT lower(trim(artist_name)))
            FROM listening_events
            WHERE {where} AND artist_name IS NOT NULL
            """,
            params,
        )
        count = _int(heard) or 0
        return count, count, None
    where, params = _music_where(period)
    bounds, bound_params = _bounds(period)
    row = _one(
        conn,
        f"""
        WITH firsts AS (
            SELECT lower(trim(artist_name)) AS key, MIN(played_at) AS first_at
            FROM listening_events
            WHERE provider_id = 'spotify'
              AND media_type = '{MEDIA_TRACK}'
              AND reconciliation <> '{RECONCILE_OVERLAP}'
              AND artist_name IS NOT NULL
            GROUP BY 1
        ),
        heard AS (
            SELECT DISTINCT lower(trim(artist_name)) AS key
            FROM listening_events
            WHERE {where} AND artist_name IS NOT NULL
        )
        SELECT
            (SELECT COUNT(*) FROM heard),
            (SELECT COUNT(*) FROM firsts
             WHERE key IN (SELECT key FROM heard)
               {bounds.replace("played_at", "first_at")})
        """,
        [*params, *bound_params],
    )
    heard_count = _int(row[0]) or 0
    discovered = _int(row[1]) or 0
    rate = discovered / heard_count if heard_count else None
    return heard_count, discovered, rate


def _artist_shares(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> list[int]:
    where, params = _music_where(period)
    rows = conn.execute(
        f"""
        SELECT SUM(ms_played)
        FROM listening_events
        WHERE {where} AND {_MEASURED}
        GROUP BY lower(trim(coalesce(artist_name, '')))
        """,
        params,
    ).fetchall()
    return [int(row[0]) for row in rows if row[0] is not None and int(row[0]) > 0]


def _concentration(shares: list[int]) -> tuple[float | None, float | None]:
    total = sum(shares)
    if total <= 0:
        return None, None
    ordered = sorted(shares, reverse=True)
    top = sum(ordered[:10]) / total
    hhi = sum((share / total) ** 2 for share in shares)
    return top, hhi


def _rediscoveries(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> list[Rediscovery]:
    where, params = _music_where(period)
    bounds, bound_params = _bounds(period)
    rows = conn.execute(
        f"""
        WITH keyed AS (
            SELECT track_name, artist_name, played_at,
                   lag(played_at) OVER (
                       PARTITION BY lower(trim(track_name)), lower(trim(coalesce(artist_name, '')))
                       ORDER BY played_at
                   ) AS prev
            FROM listening_events
            WHERE provider_id = 'spotify'
              AND media_type = '{MEDIA_TRACK}'
              AND reconciliation <> '{RECONCILE_OVERLAP}'
              AND track_name IS NOT NULL
        )
        SELECT track_name, artist_name, prev, played_at, date_diff('day', prev, played_at) AS gap
        FROM keyed
        WHERE prev IS NOT NULL
          AND date_diff('day', prev, played_at) >= {REDISCOVERY_DAYS}
          {bounds}
        ORDER BY gap DESC, played_at DESC
        LIMIT 10
        """,
        [*bound_params],
    ).fetchall()
    _ = where, params
    found: list[Rediscovery] = []
    for row in rows:
        played = _dt(row[3])
        if played is None or row[0] is None:
            continue
        found.append(
            Rediscovery(
                track_name=str(row[0]),
                artist_name=_str(row[1]),
                gap_days=_int(row[4]) or 0,
                played_at=played,
            )
        )
    return found


def _favourites(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod) -> list[FavouriteYear]:
    where, params = _music_where(period)
    rows = conn.execute(
        f"""
        WITH yearly AS (
            SELECT strftime(timezone(?, played_at), '%Y') AS year,
                   arg_max(artist_name, played_at) AS artist_name,
                   SUM(ms_played) AS ms
            FROM listening_events
            WHERE {where} AND {_MEASURED} AND artist_name IS NOT NULL
            GROUP BY 1, lower(trim(artist_name))
        ),
        ranked AS (
            SELECT year, artist_name, ms,
                   row_number() OVER (PARTITION BY year ORDER BY ms DESC, artist_name) AS rn
            FROM yearly
        )
        SELECT year, artist_name, ms FROM ranked WHERE rn = 1 ORDER BY year
        """,
        [period.timezone, *params],
    ).fetchall()
    return [
        FavouriteYear(year=str(row[0]), artist_name=str(row[1]), listening_time_ms=_int(row[2]) or 0)
        for row in rows
        if row[0] is not None and row[1] is not None
    ]


def _named(conn: duckdb.DuckDBPyConnection, period: ResolvedPeriod, column: str) -> list[NamedShare]:
    if column not in {"platform", "country"}:
        raise UsageError("Unsupported breakdown.")
    where, params = _music_where(period)
    rows = conn.execute(
        f"""
        SELECT {column} AS name,
               SUM(ms_played) FILTER (WHERE {_MEASURED}) AS ms,
               COUNT(*) AS events,
               COUNT(*) FILTER (WHERE {_MEASURED}) AS measured
        FROM listening_events
        WHERE {where} AND {_HISTORY}
        GROUP BY 1
        ORDER BY COALESCE(ms, -1) DESC, events DESC, name ASC NULLS LAST
        """,
        params,
    ).fetchall()
    return [
        NamedShare(
            name=_str(row[0]),
            listening_time_ms=_int(row[1]) if _int(row[3]) else None,
            events=_int(row[2]) or 0,
        )
        for row in rows
    ]


def _overview_notes(
    *,
    history_events: int,
    unmeasured: int,
    overlapping: int,
    sources: list[str],
    listening_ms: int | None,
) -> list[str]:
    notes: list[str] = []
    if history_events == 0 and unmeasured == 0:
        notes.append("No listening records in this period.")
    notes.append(
        "Listening time sums milliseconds_played from imported history. "
        "Missing values stay unknown and are never replaced with the track length."
    )
    notes.append(
        "A qualified play is an imported record of at least 30 seconds. "
        "Shorter records still count toward listening time."
    )
    if unmeasured:
        notes.append(
            f"{unmeasured} Spotify API observations have no measured duration and are excluded from listening time."
        )
    if overlapping:
        notes.append(
            f"{overlapping} API observations overlap imported history and were excluded "
            "so those plays are not counted twice."
        )
    if SOURCE_LEGACY in sources:
        notes.append(
            "Older streaming-history files store minute-precision end times without a time zone. "
            "Unwrapped treats those timestamps as UTC."
        )
    if history_events == 0 and unmeasured and listening_ms is None:
        notes.append(
            "This period only has Spotify recently-played observations. "
            "That endpoint keeps about the last 50 tracks and does not report how long they played."
        )
    return notes


def _average(total: int | None, days: int | None) -> int | None:
    if total is None or not days:
        return None
    return round(total / days)


def _int(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, (float, str)):
        return int(value)
    raise TypeError(f"Expected an integer from the database, got {type(value).__name__}.")


def _float(value: object) -> float | None:
    if value is None:
        return None
    if not isinstance(value, (int, float, str)) or isinstance(value, bool):
        raise TypeError(f"Expected a number from the database, got {type(value).__name__}.")
    number = float(value)
    if number != number:
        return None
    return number


def _str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _bool(value: object) -> bool | None:
    if value is None:
        return None
    return bool(value)


def _dt(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    raise DatabaseError(f"Expected a timestamp, got {type(value).__name__}.")


def _date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise DatabaseError(f"Expected a date, got {type(value).__name__}.")
