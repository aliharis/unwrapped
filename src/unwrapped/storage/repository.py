"""Write and reconcile listening records."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import duckdb

from unwrapped.constants import (
    HISTORY_SOURCES,
    LOCAL_ACCOUNT_ID,
    ORIGIN_API,
    ORIGIN_IMPORT,
    OVERLAP_WINDOW_SECONDS,
    PROVIDER_SPOTIFY,
    RECONCILE_API_ONLY,
    RECONCILE_OVERLAP,
    RECONCILE_PRIMARY,
    SOURCE_API_RECENT,
)
from unwrapped.names import name_key, stable_id
from unwrapped.providers.spotify.history import ParsedPlay


def _now() -> datetime:
    return datetime.now(UTC)


class Repository:
    def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
        self.conn = conn

    def begin(self) -> None:
        self.conn.execute("BEGIN TRANSACTION")

    def commit(self) -> None:
        self.conn.execute("COMMIT")

    def rollback(self) -> None:
        self.conn.execute("ROLLBACK")

    def ensure_local_account(self, now: datetime | None = None) -> str:
        moment = now or _now()
        self.conn.execute(
            """
            INSERT INTO accounts (
                id, provider_id, external_id, display_name, origin, created_at, updated_at
            ) VALUES (?, ?, 'local', 'Local import', ?, ?, ?)
            ON CONFLICT (provider_id, external_id) DO NOTHING
            """,
            [LOCAL_ACCOUNT_ID, PROVIDER_SPOTIFY, ORIGIN_IMPORT, moment, moment],
        )
        return LOCAL_ACCOUNT_ID

    def ensure_api_account(
        self,
        external_id: str,
        display_name: str | None,
        now: datetime | None = None,
    ) -> str:
        moment = now or _now()
        account_id = stable_id("account", external_id)
        self.conn.execute(
            """
            INSERT INTO accounts (
                id, provider_id, external_id, display_name, origin, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (provider_id, external_id) DO UPDATE SET
                display_name = excluded.display_name,
                updated_at = excluded.updated_at
            """,
            [
                account_id,
                PROVIDER_SPOTIFY,
                external_id,
                display_name,
                ORIGIN_API,
                moment,
                moment,
            ],
        )
        return account_id

    def completed_batch(self, digest: str) -> bool:
        row = self.conn.execute(
            """
            SELECT 1 FROM import_batches
            WHERE source_sha256 = ? AND status = 'success'
            LIMIT 1
            """,
            [digest],
        ).fetchone()
        return row is not None

    def existing_counts(self, source_type: str, keys: list[str]) -> dict[str, int]:
        if not keys:
            return {}
        self.conn.execute("CREATE TEMP TABLE IF NOT EXISTS _keys (content_key VARCHAR)")
        self.conn.execute("DELETE FROM _keys")
        self.conn.executemany("INSERT INTO _keys VALUES (?)", [(key,) for key in keys])
        rows = self.conn.execute(
            """
            SELECT listening_events.content_key, COUNT(*)
            FROM listening_events
            JOIN _keys ON _keys.content_key = listening_events.content_key
            WHERE listening_events.provider_id = ?
              AND listening_events.source_type = ?
            GROUP BY 1
            """,
            [PROVIDER_SPOTIFY, source_type],
        ).fetchall()
        return {str(key): int(count) for key, count in rows}

    def insert_batch(
        self,
        *,
        batch_id: str,
        label: str,
        digest: str,
        kind: str,
        read: int,
        inserted: int,
        skipped: int,
        now: datetime,
        message: str | None = None,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO import_batches (
                id, source_label, source_sha256, source_kind, status,
                records_read, records_inserted, records_skipped,
                started_at, finished_at, message
            ) VALUES (?, ?, ?, ?, 'success', ?, ?, ?, ?, ?, ?)
            """,
            [batch_id, label, digest, kind, read, inserted, skipped, now, now, message],
        )

    def stage_plays(
        self,
        plays: list[ParsedPlay],
        *,
        account_id: str,
        batch_id: str | None,
        sync_run_id: str | None,
        now: datetime | None = None,
        extra_counts: dict[str, int] | None = None,
        write: bool = True,
    ) -> tuple[int, int]:
        """Insert plays that are not already stored.

        ``extra_counts`` holds fingerprints accepted earlier in a dry run, where
        nothing has been committed yet. Returns ``(inserted, skipped)``.
        """

        if not plays:
            return 0, 0
        moment = now or _now()
        grouped: dict[str, list[ParsedPlay]] = defaultdict(list)
        for play in plays:
            grouped[play.fingerprint].append(play)
        source_type = plays[0].source_type
        if any(play.source_type != source_type for play in plays):
            raise ValueError("stage_plays requires one source type at a time")
        counts = self.existing_counts(source_type, list(grouped))
        selected: list[tuple[ParsedPlay, int]] = []
        skipped = 0
        accepted: dict[str, int] = defaultdict(int)
        for fingerprint, rows in grouped.items():
            have = counts.get(fingerprint, 0) + (extra_counts or {}).get(fingerprint, 0)
            for offset, play in enumerate(rows):
                if offset < have:
                    skipped += 1
                    continue
                selected.append((play, have + accepted[fingerprint]))
                accepted[fingerprint] += 1
        if extra_counts is not None:
            for fingerprint, count in accepted.items():
                extra_counts[fingerprint] = extra_counts.get(fingerprint, 0) + count
        if not selected or not write:
            return len(selected), skipped
        self._upsert_catalog(selected, moment)
        self._insert_events(selected, account_id, batch_id, sync_run_id, moment)
        return len(selected), skipped

    def reconcile(self) -> int:
        rows = self.conn.execute(
            """
            UPDATE listening_events AS api
            SET reconciliation = ?
            WHERE api.source_type = ?
              AND api.reconciliation = ?
              AND EXISTS (
                SELECT 1 FROM listening_events AS history
                WHERE history.source_type IN (?, ?)
                  AND history.provider_id = api.provider_id
                  AND (
                    (
                      api.track_uri IS NOT NULL
                      AND api.track_uri <> ''
                      AND history.track_uri = api.track_uri
                    )
                    OR (
                      (api.track_uri IS NULL OR api.track_uri = '')
                      AND lower(coalesce(history.track_name, ''))
                          = lower(coalesce(api.track_name, ''))
                      AND lower(coalesce(history.artist_name, ''))
                          = lower(coalesce(api.artist_name, ''))
                    )
                  )
                  AND abs(epoch(history.played_at) - epoch(api.played_at)) <= ?
              )
            RETURNING api.id
            """,
            [
                RECONCILE_OVERLAP,
                SOURCE_API_RECENT,
                RECONCILE_API_ONLY,
                HISTORY_SOURCES[0],
                HISTORY_SOURCES[1],
                OVERLAP_WINDOW_SECONDS,
            ],
        ).fetchall()
        return len(rows)

    def forget_api_data(self) -> None:
        self.conn.execute("DELETE FROM listening_events WHERE source_type = ?", [SOURCE_API_RECENT])
        self.conn.execute("DELETE FROM top_item_snapshots")
        self.conn.execute("DELETE FROM playlist_snapshots")
        self.conn.execute("DELETE FROM metadata_cache")
        self.conn.execute("DELETE FROM sync_runs")
        self.conn.execute(
            """
            DELETE FROM accounts
            WHERE origin = ?
              AND id NOT IN (
                SELECT account_id FROM listening_events WHERE account_id IS NOT NULL
              )
            """,
            [ORIGIN_API],
        )

    def latest_cursor(self) -> str | None:
        row = self.conn.execute(
            """
            SELECT cursor_after FROM sync_runs
            WHERE status IN ('success', 'partial') AND cursor_after IS NOT NULL
            ORDER BY finished_at DESC
            LIMIT 1
            """
        ).fetchone()
        if row is None or row[0] is None:
            return None
        return str(row[0])

    def record_sync(
        self,
        *,
        sync_id: str,
        started_at: datetime,
        finished_at: datetime,
        status: str,
        events_added: int,
        cursor_after: str | None,
        coverage_gap: bool,
        message: str | None,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO sync_runs (
                id, provider_id, started_at, finished_at, status, events_added,
                cursor_after, coverage_gap, message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                sync_id,
                PROVIDER_SPOTIFY,
                started_at,
                finished_at,
                status,
                events_added,
                cursor_after,
                coverage_gap,
                message,
            ],
        )

    def replace_top_items(
        self,
        account_id: str,
        fetched_at: datetime,
        item_type: str,
        time_range: str,
        items: list[tuple[int, str | None, str, str | None, str | None]],
    ) -> None:
        self.conn.execute(
            """
            DELETE FROM top_item_snapshots
            WHERE account_id = ? AND item_type = ? AND time_range = ?
            """,
            [account_id, item_type, time_range],
        )
        if not items:
            return
        self.conn.executemany(
            """
            INSERT INTO top_item_snapshots (
                id, account_id, fetched_at, item_type, time_range, item_rank,
                external_id, name, secondary_name, uri
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    str(uuid.uuid4()),
                    account_id,
                    fetched_at,
                    item_type,
                    time_range,
                    rank,
                    external_id,
                    name,
                    secondary,
                    uri,
                )
                for rank, external_id, name, secondary, uri in items
            ],
        )

    def replace_playlists(
        self,
        account_id: str,
        fetched_at: datetime,
        playlists: list[tuple[str, str, str | None, int | None]],
    ) -> None:
        self.conn.execute("DELETE FROM playlist_snapshots WHERE account_id = ?", [account_id])
        if not playlists:
            return
        self.conn.executemany(
            """
            INSERT INTO playlist_snapshots (
                id, account_id, fetched_at, playlist_id, name, owner_name, item_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (str(uuid.uuid4()), account_id, fetched_at, playlist_id, name, owner, count)
                for playlist_id, name, owner, count in playlists
            ],
        )

    def latest_top_items(self, item_type: str, time_range: str) -> list[tuple[int, str, str | None]]:
        rows = self.conn.execute(
            """
            SELECT item_rank, name, secondary_name
            FROM top_item_snapshots
            WHERE item_type = ? AND time_range = ?
              AND fetched_at = (
                SELECT MAX(fetched_at) FROM top_item_snapshots
                WHERE item_type = ? AND time_range = ?
              )
            ORDER BY item_rank
            """,
            [item_type, time_range, item_type, time_range],
        ).fetchall()
        return [(int(rank), str(name), None if secondary is None else str(secondary)) for rank, name, secondary in rows]

    def latest_playlists(self) -> list[tuple[str, str | None, int | None]]:
        rows = self.conn.execute(
            """
            SELECT name, owner_name, item_count
            FROM playlist_snapshots
            WHERE fetched_at = (SELECT MAX(fetched_at) FROM playlist_snapshots)
            ORDER BY name
            """
        ).fetchall()
        return [
            (str(name), None if owner is None else str(owner), None if count is None else int(count))
            for name, owner, count in rows
        ]

    def upsert_cache(self, key: str, kind: str, payload: str, now: datetime, ttl_days: int) -> None:
        expires = now + timedelta(days=ttl_days)
        self.conn.execute(
            """
            INSERT INTO metadata_cache (cache_key, kind, payload, fetched_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (cache_key) DO UPDATE SET
                kind = excluded.kind,
                payload = excluded.payload,
                fetched_at = excluded.fetched_at,
                expires_at = excluded.expires_at
            """,
            [key, kind, payload, now, expires],
        )

    def _upsert_catalog(self, selected: list[tuple[ParsedPlay, int]], now: datetime) -> None:
        artists: dict[str, tuple[str, str, str]] = {}
        albums: dict[str, tuple[str, str, str, str, str | None]] = {}
        tracks: dict[str, tuple[object, ...]] = {}
        links: set[tuple[str, str]] = set()
        for play, _occurrence in selected:
            artist_key = name_key(play.artist_name)
            album_key = name_key(play.album_name)
            track_name_key = name_key(play.track_name)
            if play.artist_name:
                artist_id = stable_id("art", artist_key)
                artists[artist_id] = (artist_id, play.artist_name, artist_key)
            else:
                artist_id = None
            if play.album_name:
                album_id = stable_id("alb", artist_key, album_key)
                albums[album_id] = (album_id, play.album_name, album_key, artist_key, play.artist_name)
            else:
                album_id = None
            if play.track_name:
                uri_key = play.track_uri or ""
                if play.track_uri:
                    track_id = stable_id("trk", play.track_uri)
                else:
                    track_id = stable_id("trk", track_name_key, artist_key, album_key)
                tracks[track_id] = (
                    track_id,
                    play.track_uri,
                    play.track_name,
                    track_name_key,
                    artist_key,
                    play.artist_name,
                    album_key,
                    play.album_name,
                    album_id,
                    uri_key,
                )
                if artist_id is not None:
                    links.add((track_id, artist_id))
        if artists:
            self.conn.executemany(
                """
                INSERT INTO artists (
                    id, provider_id, external_id, name, name_key, origin, created_at, updated_at
                ) VALUES (?, 'spotify', NULL, ?, ?, 'import', ?, ?)
                ON CONFLICT (provider_id, name_key) DO NOTHING
                """,
                [(item[0], item[1], item[2], now, now) for item in artists.values()],
            )
        if albums:
            self.conn.executemany(
                """
                INSERT INTO albums (
                    id, provider_id, external_id, name, name_key, artist_key, artist_name,
                    origin, created_at, updated_at
                ) VALUES (?, 'spotify', NULL, ?, ?, ?, ?, 'import', ?, ?)
                ON CONFLICT (provider_id, name_key, artist_key) DO NOTHING
                """,
                [(item[0], item[1], item[2], item[3], item[4], now, now) for item in albums.values()],
            )
        if tracks:
            self.conn.executemany(
                """
                INSERT INTO tracks (
                    id, provider_id, external_id, uri, name, name_key, artist_key, artist_name,
                    album_key, album_name, album_id, uri_key, origin, created_at, updated_at
                ) VALUES (?, 'spotify', NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'import', ?, ?)
                ON CONFLICT (id) DO NOTHING
                """,
                [
                    (
                        item[0],
                        item[1],
                        item[2],
                        item[3],
                        item[4],
                        item[5],
                        item[6],
                        item[7],
                        item[8],
                        item[9],
                        now,
                        now,
                    )
                    for item in tracks.values()
                ],
            )
        if links:
            self.conn.executemany(
                """
                INSERT INTO track_artists (track_id, artist_id, position, role)
                VALUES (?, ?, 0, 'primary')
                ON CONFLICT (track_id, artist_id, role) DO NOTHING
                """,
                list(links),
            )

    def _insert_events(
        self,
        selected: list[tuple[ParsedPlay, int]],
        account_id: str,
        batch_id: str | None,
        sync_run_id: str | None,
        now: datetime,
    ) -> None:
        rows = []
        for play, occurrence in selected:
            track_id = _track_id(play)
            reconciliation = RECONCILE_API_ONLY if play.source_type == SOURCE_API_RECENT else RECONCILE_PRIMARY
            rows.append(
                (
                    str(uuid.uuid4()),
                    PROVIDER_SPOTIFY,
                    account_id,
                    track_id,
                    play.track_name,
                    play.artist_name,
                    play.album_name,
                    play.track_uri,
                    play.played_at,
                    play.timestamp_semantics,
                    play.ms_played,
                    play.source_type,
                    play.fingerprint,
                    occurrence,
                    batch_id,
                    sync_run_id,
                    reconciliation,
                    play.media_type,
                    play.platform,
                    play.country,
                    play.shuffle,
                    play.skipped,
                    play.offline,
                    play.reason_start,
                    play.reason_end,
                    play.episode_name,
                    play.episode_show_name,
                    play.context_type,
                    now,
                )
            )
        self.conn.executemany(
            """
            INSERT INTO listening_events (
                id, provider_id, account_id, track_id, track_name, artist_name, album_name,
                track_uri, played_at, timestamp_semantics, ms_played, source_type, content_key,
                occurrence, import_batch_id, sync_run_id, reconciliation, media_type, platform,
                country, shuffle, skipped, offline, reason_start, reason_end, episode_name,
                episode_show_name, context_type, created_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT (provider_id, source_type, content_key, occurrence) DO NOTHING
            """,
            rows,
        )


def _track_id(play: ParsedPlay) -> str | None:
    if not play.track_name and not play.track_uri:
        return None
    if play.track_uri:
        return stable_id("trk", play.track_uri)
    return stable_id(
        "trk",
        name_key(play.track_name),
        name_key(play.artist_name),
        name_key(play.album_name),
    )
