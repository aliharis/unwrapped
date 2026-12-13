"""Synthetic history used by the tests. None of it is a real listening export."""

from __future__ import annotations

import json
from pathlib import Path

TINY_RECORDS: list[dict[str, object]] = [
    {
        "ts": "2024-01-01T10:00:00Z",
        "ms_played": 180_000,
        "master_metadata_track_name": "Track A",
        "master_metadata_album_artist_name": "Artist One",
        "master_metadata_album_album_name": "Album X",
        "spotify_track_uri": "spotify:track:aaa",
        "skipped": False,
        "shuffle": False,
        "platform": "linux",
        "conn_country": "GB",
        "reason_start": "clickrow",
        "reason_end": "trackdone",
        "ip_addr": "203.0.113.9",
        "username": "not-stored",
        "user_agent": "not-stored",
    },
    {
        "ts": "2024-01-01T10:05:00Z",
        "ms_played": 10_000,
        "master_metadata_track_name": "Track A",
        "master_metadata_album_artist_name": "Artist One",
        "master_metadata_album_album_name": "Album X",
        "spotify_track_uri": "spotify:track:aaa",
        "skipped": True,
        "shuffle": True,
    },
    {
        "ts": "2024-01-02T10:00:00Z",
        "ms_played": 200_000,
        "master_metadata_track_name": "Track B",
        "master_metadata_album_artist_name": "Artist One",
        "master_metadata_album_album_name": "Album X",
        "spotify_track_uri": "spotify:track:bbb",
        "skipped": False,
    },
    {
        "ts": "2024-01-03T10:00:00Z",
        "ms_played": 240_000,
        "master_metadata_track_name": "Track C",
        "master_metadata_album_artist_name": "Artist Two",
        "master_metadata_album_album_name": "Album Y",
        "spotify_track_uri": "spotify:track:ccc",
        "skipped": False,
    },
    {
        "ts": "2024-01-04T10:00:00Z",
        "ms_played": 180_000,
        "master_metadata_track_name": "Track A",
        "master_metadata_album_artist_name": "Artist One",
        "master_metadata_album_album_name": "Album X",
        "spotify_track_uri": "spotify:track:aaa",
        "skipped": False,
    },
    {
        "ts": "2024-03-01T10:00:00Z",
        "ms_played": 180_000,
        "master_metadata_track_name": "Track A",
        "master_metadata_album_artist_name": "Artist One",
        "master_metadata_album_album_name": "Album X",
        "spotify_track_uri": "spotify:track:aaa",
        "skipped": False,
    },
    {
        "ts": "2024-01-01T20:00:00Z",
        "ms_played": 600_000,
        "episode_name": "Night Desk",
        "episode_show_name": "Night Desk",
        "spotify_episode_uri": "spotify:episode:ep1",
    },
]


def write_history(path: Path, records: list[dict[str, object]] | None = None) -> Path:
    path.write_text(json.dumps(records if records is not None else TINY_RECORDS), encoding="utf-8")
    return path
