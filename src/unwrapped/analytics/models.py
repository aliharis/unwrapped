"""Typed analytics results shared by the CLI, exports, reports, and library."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class YearComparison(_Model):
    previous_year: int
    previous_listening_ms: int | None
    current_listening_ms: int | None
    change_ratio: float | None


class Overview(_Model):
    period_label: str
    period_kind: str
    timezone: str
    period_start: datetime | None
    period_end: datetime | None
    listening_time_ms: int | None
    qualified_plays: int
    short_plays: int
    history_events: int
    unmeasured_events: int
    overlapping_events: int
    history_unknown_duration: int
    unique_tracks: int
    unique_artists: int
    unique_albums: int
    active_days: int
    average_daily_ms: int | None
    average_active_day_ms: int | None
    longest_streak_days: int
    longest_streak_start: date | None
    longest_streak_end: date | None
    most_active_day: date | None
    most_active_day_ms: int | None
    most_active_month: str | None
    most_active_month_ms: int | None
    first_played_at: datetime | None
    last_played_at: datetime | None
    sources: list[str]
    podcast_listening_ms: int | None
    audiobook_listening_ms: int | None
    skip_rate: float | None
    shuffle_rate: float | None
    completion_rate: float | None
    tracked_with_duration: int
    year_comparison: YearComparison | None
    notes: list[str]


class ArtistStat(_Model):
    rank: int
    artist_name: str | None
    listening_time_ms: int | None
    qualified_plays: int
    unmeasured_plays: int
    events: int
    unique_tracks: int
    first_played_at: datetime | None
    last_played_at: datetime | None


class TrackStat(_Model):
    rank: int
    track_name: str
    artist_name: str | None
    album_name: str | None
    track_uri: str | None
    listening_time_ms: int | None
    qualified_plays: int
    unmeasured_plays: int
    events: int
    first_played_at: datetime | None
    last_played_at: datetime | None
    skip_rate: float | None
    completion_rate: float | None


class AlbumStat(_Model):
    rank: int
    album_name: str
    artist_name: str | None
    listening_time_ms: int | None
    qualified_plays: int
    events: int
    unique_tracks: int


class HistoryEntry(_Model):
    played_at: datetime
    track_name: str | None
    artist_name: str | None
    album_name: str | None
    track_uri: str | None
    ms_played: int | None
    source_type: str
    media_type: str
    reconciliation: str
    skipped: bool | None
    shuffle: bool | None
    offline: bool | None
    platform: str | None
    country: str | None
    timestamp_semantics: str | None = None
    reason_start: str | None = None
    reason_end: str | None = None


class Bucket(_Model):
    key: str
    listening_time_ms: int | None
    qualified_plays: int
    events: int


class Temporal(_Model):
    hours: list[Bucket]
    weekdays: list[Bucket]
    months: list[Bucket]
    years: list[Bucket]
    weekday_listening_ms: int | None
    weekend_listening_ms: int | None


class SessionSummary(_Model):
    count: int
    median_duration_ms: int | None
    longest_duration_ms: int | None


class Rediscovery(_Model):
    track_name: str
    artist_name: str | None
    gap_days: int
    played_at: datetime


class FavouriteYear(_Model):
    year: str
    artist_name: str
    listening_time_ms: int


class NamedShare(_Model):
    name: str | None
    listening_time_ms: int | None
    events: int


class Advanced(_Model):
    sessions: SessionSummary
    discovery_rate: float | None
    artists_discovered: int
    artists_heard: int
    top_10_share: float | None
    artist_concentration_hhi: float | None
    rediscoveries: list[Rediscovery]
    favourites_by_year: list[FavouriteYear]
    platforms: list[NamedShare]
    countries: list[NamedShare]
    notes: list[str] = Field(default_factory=list)


class GenreStat(_Model):
    rank: int
    genre: str
    listening_time_ms: int
    events: int


class GenreReport(_Model):
    available: bool
    reason: str
    coverage_artists: int = 0
    artists_with_genres: int = 0
    genres: list[GenreStat] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
