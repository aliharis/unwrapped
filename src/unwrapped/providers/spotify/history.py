"""Parse Spotify streaming-history JSON.

Two families are supported:

* Extended streaming history (``ts``, ``ms_played``, master metadata).
* Account-data streaming history from about the past year (``endTime``,
  ``artistName``, ``trackName``, ``msPlayed``). Older files record ``endTime``
  to the minute and do not carry a time zone. Those timestamps are stored as
  UTC with semantics ``end_assumed_utc``.

IP addresses, user names, and user-agent strings are dropped.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from unwrapped.constants import (
    MEDIA_AUDIOBOOK,
    MEDIA_EPISODE,
    MEDIA_TRACK,
    SOURCE_EXTENDED,
    SOURCE_LEGACY,
)
from unwrapped.exceptions import HistoryImportError
from unwrapped.names import content_key

_COUNTRY = re.compile(r"^[A-Za-z]{2}$")
_WRAPPERS = ("items", "records", "streaming_history", "streams")
_DROPPED = {
    "ip_addr",
    "ip_addr_decrypted",
    "username",
    "user_agent",
    "useragent",
    "offline_timestamp",
    "incognito_mode",
}


@dataclass(frozen=True)
class ParsedPlay:
    played_at: datetime
    timestamp_semantics: str
    ms_played: int | None
    track_name: str | None
    artist_name: str | None
    album_name: str | None
    track_uri: str | None
    source_type: str
    media_type: str
    platform: str | None
    country: str | None
    shuffle: bool | None
    skipped: bool | None
    offline: bool | None
    reason_start: str | None
    reason_end: str | None
    episode_name: str | None
    episode_show_name: str | None
    fingerprint: str
    context_type: str | None = None

    @property
    def long_playback(self) -> bool:
        return self.ms_played is not None and self.ms_played > 12 * 60 * 60 * 1000


@dataclass(frozen=True)
class ParseOutcome:
    plays: list[ParsedPlay]
    invalid: int
    ignored_fields: tuple[str, ...]


def parse_history_text(text: str, *, label: str) -> ParseOutcome:
    try:
        values = list(_json_values(text))
    except json.JSONDecodeError as exc:
        raise HistoryImportError(f"Could not parse JSON in {label}: {exc.msg} (line {exc.lineno}).") from exc
    records: list[dict[str, object]] = []
    for value in values:
        records.extend(_expand(value, label))
    plays: list[ParsedPlay] = []
    invalid = 0
    dropped: set[str] = set()
    saw_history_shape = False
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            invalid += 1
            continue
        dropped.update(key for key in _DROPPED if key in record)
        kind = _classify(record)
        if kind is None:
            continue
        saw_history_shape = True
        try:
            play = _parse_record(record, kind)
        except ValueError:
            invalid += 1
            continue
        if play is None:
            invalid += 1
            continue
        plays.append(play)
        _ = index
    if records and not saw_history_shape and not plays:
        return ParseOutcome([], 0, tuple(sorted(dropped)))
    return ParseOutcome(plays, invalid, tuple(sorted(dropped)))


def looks_like_history(text: str) -> bool:
    try:
        outcome = parse_history_text(text, label="input")
    except HistoryImportError:
        return False
    return bool(outcome.plays)


def _json_values(text: str) -> list[object]:
    decoder = json.JSONDecoder()
    index = 0
    length = len(text)
    values: list[object] = []
    while index < length:
        while index < length and text[index].isspace():
            index += 1
        if index >= length:
            break
        value, end = decoder.raw_decode(text, index)
        values.append(value)
        index = end
    if not values:
        raise json.JSONDecodeError("Empty document", text, 0)
    return values


def _expand(value: object, label: str) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        for key in _WRAPPERS:
            nested = value.get(key)
            if isinstance(nested, list):
                return [item for item in nested if isinstance(item, dict)]
        if "ts" in value or "endTime" in value:
            return [value]
        return []
    raise HistoryImportError(f"{label} must contain a JSON object or an array of streaming-history objects.")


def _classify(record: dict[str, object]) -> str | None:
    if "ts" in record and (
        "ms_played" in record
        or "master_metadata_track_name" in record
        or "episode_name" in record
        or "audiobook_title" in record
    ):
        return SOURCE_EXTENDED
    if "endTime" in record and "msPlayed" in record and ("trackName" in record or "artistName" in record):
        return SOURCE_LEGACY
    return None


def _parse_record(record: dict[str, object], kind: str) -> ParsedPlay | None:
    if kind == SOURCE_EXTENDED:
        played_at, semantics = _parse_extended_time(record.get("ts"))
        ms_played = _require_ms(record.get("ms_played"), required=False)
        track_name = _text(record.get("master_metadata_track_name"))
        artist_name = _text(record.get("master_metadata_album_artist_name"))
        album_name = _text(record.get("master_metadata_album_album_name"))
        track_uri = _uri(record.get("spotify_track_uri"))
        episode_name = _text(record.get("episode_name"))
        episode_show = _text(record.get("episode_show_name"))
        audiobook = _text(record.get("audiobook_title")) or _text(record.get("audiobook_chapter_title"))
        if audiobook:
            media_type = MEDIA_AUDIOBOOK
            track_name = track_name or _text(record.get("audiobook_chapter_title")) or audiobook
            album_name = album_name or _text(record.get("audiobook_title"))
        elif episode_name or _uri(record.get("spotify_episode_uri")):
            media_type = MEDIA_EPISODE
            track_uri = track_uri or _uri(record.get("spotify_episode_uri"))
        elif track_name or track_uri:
            media_type = MEDIA_TRACK
        else:
            return None
        platform = _text(record.get("platform"), limit=300)
        country = _country(record.get("conn_country"))
        shuffle = _bool(record.get("shuffle")) if "shuffle" in record else None
        skipped = _bool(record.get("skipped")) if "skipped" in record else None
        offline = _bool(record.get("offline")) if "offline" in record else None
        reason_start = _token(record.get("reason_start"))
        reason_end = _token(record.get("reason_end"))
    else:
        played_at, semantics = _parse_legacy_time(record.get("endTime"))
        ms_played = _require_ms(record.get("msPlayed"), required=True)
        track_name = _text(record.get("trackName"))
        artist_name = _text(record.get("artistName"))
        album_name = None
        track_uri = None
        episode_name = None
        episode_show = None
        media_type = MEDIA_TRACK
        platform = None
        country = None
        shuffle = None
        skipped = None
        offline = None
        reason_start = None
        reason_end = None
        if track_name is None and artist_name is None:
            return None
    if ms_played is not None and ms_played < 0:
        raise ValueError("negative duration")
    fingerprint = content_key(
        source_type=kind,
        played_at=played_at,
        track_uri=track_uri,
        track_name=track_name,
        artist_name=artist_name,
        album_name=album_name,
        ms_played=ms_played,
    )
    return ParsedPlay(
        played_at=played_at,
        timestamp_semantics=semantics,
        ms_played=ms_played,
        track_name=track_name,
        artist_name=artist_name,
        album_name=album_name,
        track_uri=track_uri,
        source_type=kind,
        media_type=media_type,
        platform=platform,
        country=country,
        shuffle=shuffle,
        skipped=skipped,
        offline=offline,
        reason_start=reason_start,
        reason_end=reason_end,
        episode_name=episode_name,
        episode_show_name=episode_show,
        fingerprint=fingerprint,
    )


def _parse_extended_time(value: object) -> tuple[datetime, str]:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing ts")
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("bad ts") from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC), "end_assumed_utc"
    return parsed.astimezone(UTC), "end"


def _parse_legacy_time(value: object) -> tuple[datetime, str]:
    if not isinstance(value, str):
        raise ValueError("missing endTime")
    text = value.strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.replace(tzinfo=UTC), "end_assumed_utc"
    raise ValueError("bad endTime")


def _require_ms(value: object, *, required: bool) -> int | None:
    if value is None:
        if required:
            raise ValueError("missing ms")
        return None
    if isinstance(value, bool):
        raise ValueError("bad ms")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, float) and math.isfinite(value) and value >= 0:
        parsed = round(value)
    elif isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
    else:
        raise ValueError("bad ms")
    if parsed < 0:
        raise ValueError("negative ms")
    return parsed


def _text(value: object, *, limit: int = 2000) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return None
    if len(text) > limit:
        raise ValueError("field too long")
    return text


def _uri(value: object) -> str | None:
    text = _text(value, limit=200)
    if text and text.startswith("spotify:"):
        return text
    return None


def _country(value: object) -> str | None:
    text = _text(value, limit=8)
    if text and _COUNTRY.fullmatch(text):
        return text.upper()
    return None


def _token(value: object) -> str | None:
    text = _text(value, limit=64)
    if text is None:
        return None
    if any(not ch.isprintable() for ch in text):
        return None
    return text


def _bool(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1"}:
            return True
        if lowered in {"false", "0"}:
            return False
    return None
