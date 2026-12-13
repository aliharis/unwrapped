"""Synthetic listening history for trying Unwrapped without a Spotify account.

The artists and tracks are real, but every play, timestamp, and track URI is made up.
Importing it twice does not inflate statistics.
"""

from __future__ import annotations

import json
import random
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from unwrapped.services.importer import import_history
from unwrapped.services.results import ImportResult
from unwrapped.storage.database import Database

_CATALOG: tuple[tuple[str, str, str, str], ...] = (
    ("The Police", "Synchronicity", "Every Breath You Take", "spotify:track:demo00000000000001"),
    ("The Police", "Ghost in the Machine", "Every Little Thing She Does Is Magic", "spotify:track:demo00000000000002"),
    ("The Police", "Reggatta de Blanc", "Message In A Bottle", "spotify:track:demo00000000000003"),
    ("The Police", "Outlandos d'Amour", "Roxanne", "spotify:track:demo00000000000004"),
    ("Kings of Leon", "Only by the Night", "Sex on Fire", "spotify:track:demo00000000000005"),
    ("Kings of Leon", "Only by the Night", "Use Somebody", "spotify:track:demo00000000000006"),
    ("Kings of Leon", "Only by the Night", "Closer", "spotify:track:demo00000000000007"),
    ("Fleetwood Mac", "Tango in the Night", "Everywhere", "spotify:track:demo00000000000008"),
    ("Fleetwood Mac", "Fleetwood Mac", "Rhiannon", "spotify:track:demo00000000000009"),
    ("Fleetwood Mac", "Rumours", "Dreams", "spotify:track:demo00000000000010"),
    ("Moby", "Play", "Porcelain", "spotify:track:demo00000000000011"),
    ("The Goo Goo Dolls", "Dizzy Up the Girl", "Iris", "spotify:track:demo00000000000012"),
    ("David Gray", "White Ladder", "Babylon", "spotify:track:demo00000000000013"),
    ("Bob Marley & The Wailers", "Natty Dread", "Natty Dread", "spotify:track:demo00000000000014"),
    ("The Weeknd", "Starboy", "I Feel It Coming", "spotify:track:demo00000000000015"),
    ("The Verve", "Urban Hymns", "Lucky Man", "spotify:track:demo00000000000016"),
    ("Guns N' Roses", "Appetite for Destruction", "Welcome To The Jungle", "spotify:track:demo00000000000017"),
    ("Black Eyed Peas", "The E.N.D.", "Imma Be", "spotify:track:demo00000000000018"),
    ("New Radicals", "Maybe You've Been Brainwashed Too", "You Get What You Give", "spotify:track:demo00000000000019"),
    ("Gorillaz", "Demon Days", "Feel Good Inc.", "spotify:track:demo00000000000020"),
    ("Jack Johnson", "In Between Dreams", "Banana Pancakes", "spotify:track:demo00000000000021"),
    ("Tame Impala", "Currents", "The Less I Know the Better", "spotify:track:demo00000000000022"),
    ("MGMT", "Oracular Spectacular", "Electric Feel", "spotify:track:demo00000000000023"),
    ("Pearl Jam", "Ten", "Black", "spotify:track:demo00000000000024"),
    ("Snow Patrol", "Eyes Open", "Chasing Cars", "spotify:track:demo00000000000025"),
    ("Cocteau Twins", "Heaven or Las Vegas", "Heaven or Las Vegas", "spotify:track:demo00000000000026"),
    ("Empire Of The Sun", "Walking on a Dream", "Walking on a Dream", "spotify:track:demo00000000000027"),
    ("The Black Keys", "El Camino", "Lonely Boy", "spotify:track:demo00000000000028"),
)
_PLATFORMS = ("linux", "android", "macOS", "web player")
_COUNTRIES = ("GB", "JP", "US", "DE")


def demo_records() -> list[dict[str, object]]:
    """Return extended-history objects. One row carries an IP address that import drops."""

    rng = random.Random(2026)
    records: list[dict[str, object]] = []
    day = date(2024, 2, 1)
    end = date(2025, 11, 30)
    while day <= end:
        forced = day.year == 2025 and day.month == 3
        if forced or rng.random() < 0.42:
            count = rng.randint(1, 3) if not forced else rng.randint(1, 2)
            hour = rng.choice((8, 12, 18, 19, 20, 21, 22, 23))
            minute = rng.randint(0, 50)
            for index in range(count):
                artist, album, track, uri = _CATALOG[rng.randrange(len(_CATALOG))]
                played = datetime(day.year, day.month, day.day, hour, min(minute + index * 4, 59), tzinfo=UTC)
                short = rng.random() < 0.08
                record: dict[str, object] = {
                    "ts": played.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "ms_played": rng.randint(4_000, 20_000) if short else rng.randint(120_000, 240_000),
                    "master_metadata_track_name": track,
                    "master_metadata_album_artist_name": artist,
                    "master_metadata_album_album_name": album,
                    "spotify_track_uri": uri,
                    "platform": _PLATFORMS[day.toordinal() % len(_PLATFORMS)],
                    "conn_country": _COUNTRIES[day.toordinal() % len(_COUNTRIES)],
                    "shuffle": rng.random() < 0.35,
                    "skipped": short,
                    "offline": rng.random() < 0.05,
                    "reason_start": "clickrow",
                    "reason_end": "endplay" if short else "trackdone",
                }
                if not records:
                    record["ip_addr"] = "203.0.113.9"
                    record["username"] = "demo-listener"
                    record["user_agent"] = "should-not-be-stored"
                records.append(record)
        day += timedelta(days=1)
    records.append(
        {
            "ts": "2025-06-15T21:00:00Z",
            "ms_played": 1_800_000,
            "episode_name": "The Overnight Desk",
            "episode_show_name": "Night Desk",
            "spotify_episode_uri": "spotify:episode:demo00000000000001",
            "platform": "android",
            "conn_country": "GB",
        }
    )
    return records


def demo_json() -> str:
    return json.dumps(demo_records(), ensure_ascii=False, indent=2) + "\n"


def install_demo(database: Database, home: Path) -> ImportResult:
    """Write the synthetic file under the home directory and import it."""

    directory = home / "demo"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "streaming_history.json"
    path.write_text(demo_json(), encoding="utf-8")
    return import_history(database, path)
