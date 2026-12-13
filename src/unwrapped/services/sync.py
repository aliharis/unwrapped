"""Synchronise the small window of listening data Spotify's Web API exposes.

Imported extended history remains the source of listening time. API rows are
stored with unknown duration and reconciled against history instead of being
added to it.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from unwrapped.config import Settings
from unwrapped.constants import (
    MEDIA_TRACK,
    METADATA_TTL_DAYS,
    SOURCE_API_RECENT,
    TOP_TIME_RANGES,
)
from unwrapped.exceptions import (
    AuthenticationError,
    AuthorizationError,
    EndpointUnavailable,
    ProviderError,
    UnwrappedError,
)
from unwrapped.names import content_key
from unwrapped.providers.spotify.client import SpotifyClient
from unwrapped.providers.spotify.credentials import CredentialStore
from unwrapped.providers.spotify.history import ParsedPlay
from unwrapped.providers.spotify.models import RecentPlay
from unwrapped.services.results import SyncResult
from unwrapped.storage.database import Database
from unwrapped.storage.repository import Repository

# A full page whose oldest play is this far after the previous cursor may have
# skipped activity. Spotify only retains about 50 recent tracks.
_GAP_SECONDS = 15 * 60


def run_sync(
    database: Database,
    settings: Settings,
    store: CredentialStore,
    *,
    enrich: bool = True,
    enrich_limit: int = 100,
    client: SpotifyClient | None = None,
) -> SyncResult:
    """Fetch recently played tracks, top-item snapshots, and optional metadata."""

    if not settings.spotify_client_id:
        raise AuthenticationError(
            "Spotify client_id is not set. Import extended streaming history without "
            "the API, or set the client ID and run unwrapped auth login."
        )
    owns_client = client is None
    api = client or SpotifyClient(client_id=settings.spotify_client_id, store=store)
    notes: list[str] = []
    try:
        profile = api.profile()
        previous = _previous_cursor(database)
        recent = api.recently_played(after_ms=previous, limit=50)
        gap = _coverage_gap(recent, previous)
        if gap:
            notes.append(
                "Spotify returned a full page and the oldest play is well after the "
                "previous sync. Some recent plays may be missing. Extended streaming "
                "history is the complete record."
            )
        tops: list[tuple[str, str, list[tuple[int, str | None, str, str | None, str | None]]]] = []
        for kind in ("artists", "tracks"):
            for time_range in TOP_TIME_RANGES:
                try:
                    items = api.top(kind, time_range)
                except (AuthorizationError, EndpointUnavailable, ProviderError) as exc:
                    notes.append(f"Top {kind} ({time_range}) were not available: {exc}")
                    continue
                tops.append(
                    (
                        kind,
                        time_range,
                        [(item.rank, item.external_id, item.name, item.secondary_name, item.uri) for item in items],
                    )
                )
        try:
            playlists = api.playlists()
        except (AuthorizationError, EndpointUnavailable, ProviderError) as exc:
            playlists = []
            notes.append(f"Playlists were not available: {exc}")
        added, cursor = _store_sync(
            database,
            external_id=profile.id,
            display_name=profile.display_name,
            previous_cursor=previous,
            recent=recent,
            tops=tops,
            playlists=[(item.id, item.name, item.owner_name, item.item_count) for item in playlists],
            gap=gap,
            notes=notes,
        )
        enriched = 0
        if enrich:
            try:
                enriched = _enrich(database, api, limit=enrich_limit)
            except UnwrappedError as exc:
                notes.append(f"Metadata enrichment stopped: {exc}")
        status = "success" if not notes else "partial"
        message = " ".join(notes) if notes else "Sync finished."
        return SyncResult(
            status=status,
            events_added=added,
            cursor_after=str(cursor) if cursor is not None else None,
            coverage_gap=gap,
            playlists=len(playlists),
            enriched=enriched,
            message=message,
        )
    finally:
        if owns_client:
            api.close()


def run_watch(
    database: Database,
    settings: Settings,
    store: CredentialStore,
    *,
    interval_seconds: int,
    sleep: Callable[[float], None],
    iterations: int | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_message: Callable[[str], None] | None = None,
    client: SpotifyClient | None = None,
) -> datetime | None:
    """Run sync in the foreground until stopped. Returns the last success time."""

    if interval_seconds < 60:
        interval_seconds = 60
    stop = should_stop or (lambda: False)
    last_success: datetime | None = None
    completed = 0
    while not stop():
        try:
            result = run_sync(database, settings, store, client=client)
        except (AuthenticationError, AuthorizationError):
            raise
        except UnwrappedError as exc:
            if on_message is not None:
                on_message(str(exc))
        else:
            last_success = datetime.now(UTC)
            if on_message is not None:
                on_message(f"Added {result.events_added} API observations. {result.message}".strip())
        completed += 1
        if iterations is not None and completed >= iterations:
            break
        remaining = float(interval_seconds)
        while remaining > 0 and not stop():
            step = min(1.0, remaining)
            sleep(step)
            remaining -= step
    return last_success


def _previous_cursor(database: Database) -> int | None:
    with database.session() as conn:
        raw = Repository(conn).latest_cursor()
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _coverage_gap(recent: list[RecentPlay], previous: int | None) -> bool:
    if previous is None or len(recent) < 50:
        return False
    oldest = min(item.played_at for item in recent)
    return oldest.timestamp() - (previous / 1000) > _GAP_SECONDS


def _store_sync(
    database: Database,
    *,
    external_id: str,
    display_name: str | None,
    previous_cursor: int | None,
    recent: list[RecentPlay],
    tops: list[tuple[str, str, list[tuple[int, str | None, str, str | None, str | None]]]],
    playlists: list[tuple[str, str, str | None, int | None]],
    gap: bool,
    notes: list[str],
) -> tuple[int, int | None]:
    now = datetime.now(UTC)
    sync_id = str(uuid.uuid4())
    plays = [_to_play(item) for item in recent]
    cursor = _cursor(recent)
    if cursor is None:
        cursor = previous_cursor
    with database.session() as conn:
        repo = Repository(conn)
        account_id = repo.ensure_api_account(external_id, display_name, now)
        repo.begin()
        try:
            added, _skipped = repo.stage_plays(
                plays,
                account_id=account_id,
                batch_id=None,
                sync_run_id=sync_id,
                now=now,
            )
            repo.reconcile()
            fetched = now
            for kind, time_range, items in tops:
                repo.replace_top_items(account_id, fetched, kind, time_range, items)
            if playlists:
                repo.replace_playlists(account_id, fetched, playlists)
            repo.record_sync(
                sync_id=sync_id,
                started_at=now,
                finished_at=datetime.now(UTC),
                status="partial" if notes or gap else "success",
                events_added=added,
                cursor_after=str(cursor) if cursor is not None else None,
                coverage_gap=gap,
                message=" ".join(notes) or None,
            )
            repo.commit()
        except Exception:
            repo.rollback()
            raise
    return added, cursor


def _enrich(database: Database, api: SpotifyClient, *, limit: int) -> int:
    with database.session() as conn:
        rows = conn.execute(
            """
            SELECT track_uri FROM listening_events
            WHERE track_uri LIKE 'spotify:track:%'
              AND track_uri NOT IN (
                SELECT cache_key FROM metadata_cache WHERE expires_at > current_timestamp
              )
            GROUP BY 1
            ORDER BY COUNT(*) DESC
            LIMIT ?
            """,
            [max(limit, 0)],
        ).fetchall()
    uris = [str(row[0]) for row in rows]
    ids = [uri.split(":")[-1] for uri in uris if uri.count(":") >= 2]
    if not ids:
        return 0
    tracks = api.track_metadata(ids[:limit])
    artist_ids = [artist_id for track in tracks for artist_id in track.artist_ids]
    artists, genres_available = api.artist_metadata(artist_ids[:limit])
    now = datetime.now(UTC)
    with database.session() as conn:
        repo = Repository(conn)
        for track in tracks:
            payload = json.dumps(
                {
                    "id": track.id,
                    "name": track.name,
                    "duration_ms": track.duration_ms,
                    "uri": track.uri,
                }
            )
            key = track.uri or f"spotify:track:{track.id}"
            repo.upsert_cache(key, "track", payload, now, METADATA_TTL_DAYS)
        for artist in artists:
            repo.upsert_cache(
                f"spotify:artist:{artist.id}",
                "artist",
                json.dumps(
                    {
                        "id": artist.id,
                        "name": artist.name,
                        "genres": artist.genres or [],
                        "genres_available": artist.genres_available and genres_available,
                    }
                ),
                now,
                METADATA_TTL_DAYS,
            )
        repo.upsert_cache(
            "capability:artist_genres",
            "capability",
            json.dumps({"genres_available": genres_available}),
            now,
            METADATA_TTL_DAYS,
        )
    return len(tracks)


def _to_play(item: RecentPlay) -> ParsedPlay:
    fingerprint = content_key(
        source_type=SOURCE_API_RECENT,
        played_at=item.played_at,
        track_uri=item.track_uri,
        track_name=item.track_name,
        artist_name=item.artist_name,
        album_name=item.album_name,
        ms_played=None,
    )
    return ParsedPlay(
        played_at=item.played_at,
        timestamp_semantics="played_at",
        ms_played=None,
        track_name=item.track_name,
        artist_name=item.artist_name,
        album_name=item.album_name,
        track_uri=item.track_uri,
        source_type=SOURCE_API_RECENT,
        media_type=MEDIA_TRACK,
        platform=None,
        country=None,
        shuffle=None,
        skipped=None,
        offline=None,
        reason_start=None,
        reason_end=None,
        episode_name=None,
        episode_show_name=None,
        fingerprint=fingerprint,
        context_type=item.context_type,
    )


def _cursor(recent: list[RecentPlay]) -> int | None:
    if not recent:
        return None
    newest = max(item.played_at for item in recent)
    return int(newest.timestamp() * 1000)
