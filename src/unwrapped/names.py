"""Stable identifiers and the listening-event fingerprint."""

from __future__ import annotations

import hashlib
import unicodedata
from datetime import UTC, datetime


def name_key(value: str | None) -> str:
    """Case-folded key used only for identity, never for display."""

    if not value:
        return ""
    text = unicodedata.normalize("NFC", value).casefold()
    return " ".join(text.split())


def stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


def canonical_timestamp(value: datetime) -> str:
    utc = value.astimezone(UTC).replace(microsecond=0)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def content_key(
    *,
    source_type: str,
    played_at: datetime,
    track_uri: str | None,
    track_name: str | None,
    artist_name: str | None,
    album_name: str | None,
    ms_played: int | None,
) -> str:
    """Fingerprint one logical play.

    Occurrence numbers distinguish legitimate repeats that share this fingerprint.
    Importing overlapping exports keeps the highest multiplicity seen for a
    fingerprint instead of adding the files together.
    """

    parts = [
        source_type,
        canonical_timestamp(played_at),
        track_uri or "",
        name_key(track_name),
        name_key(artist_name),
        name_key(album_name),
        "" if ms_played is None else str(ms_played),
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
