"""Typed views of the Spotify Web API payloads Unwrapped actually uses.

Unknown fields are ignored. Missing track objects are skipped rather than
invented. Duration from these payloads is catalogue metadata, never listening time.
"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class UserProfile(_Model):
    id: str
    display_name: str | None = None


class RecentPlay(_Model):
    played_at: datetime
    track_id: str | None
    track_name: str
    track_uri: str | None
    artist_name: str | None
    album_name: str | None
    duration_ms: int | None
    context_type: str | None


class TopItem(_Model):
    rank: int
    external_id: str | None
    name: str
    secondary_name: str | None
    uri: str | None


class PlaylistInfo(_Model):
    id: str
    name: str
    owner_name: str | None
    item_count: int | None


class TrackMetadata(_Model):
    id: str
    name: str
    uri: str | None
    duration_ms: int | None
    artist_ids: list[str]


class ArtistMetadata(_Model):
    id: str
    name: str
    genres: list[str] | None
    genres_available: bool


def parse_profile(payload: dict[str, object]) -> UserProfile:
    identifier = payload.get("id")
    if not isinstance(identifier, str) or not identifier:
        raise ValueError("Spotify profile did not include an id.")
    name = payload.get("display_name")
    return UserProfile(id=identifier, display_name=name if isinstance(name, str) else None)


def parse_recent(payload: dict[str, object]) -> list[RecentPlay]:
    items = payload.get("items")
    if not isinstance(items, list):
        return []
    plays: list[RecentPlay] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        parsed = _recent_item(item)
        if parsed is not None:
            plays.append(parsed)
    return plays


def parse_top(payload: dict[str, object], *, kind: str) -> list[TopItem]:
    items = payload.get("items")
    if not isinstance(items, list):
        return []
    ranked: list[TopItem] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        external_id = item.get("id")
        uri = item.get("uri")
        secondary: str | None = None
        if kind == "tracks":
            artists = item.get("artists")
            if isinstance(artists, list) and artists and isinstance(artists[0], dict):
                artist_name = artists[0].get("name")
                secondary = artist_name if isinstance(artist_name, str) else None
        ranked.append(
            TopItem(
                rank=index,
                external_id=external_id if isinstance(external_id, str) else None,
                name=name.strip(),
                secondary_name=secondary,
                uri=uri if isinstance(uri, str) else None,
            )
        )
    return ranked


def parse_playlists(items: list[dict[str, object]]) -> list[PlaylistInfo]:
    found: list[PlaylistInfo] = []
    for item in items:
        identifier = item.get("id")
        name = item.get("name")
        if not isinstance(identifier, str) or not isinstance(name, str):
            continue
        owner = item.get("owner")
        owner_name = None
        if isinstance(owner, dict) and isinstance(owner.get("display_name"), str):
            owner_name = owner["display_name"]
        count = _playlist_count(item)
        found.append(PlaylistInfo(id=identifier, name=name, owner_name=owner_name, item_count=count))
    return found


def parse_tracks(payload: dict[str, object]) -> list[TrackMetadata]:
    raw = payload.get("tracks")
    if not isinstance(raw, list):
        return []
    found: list[TrackMetadata] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        parsed = _track_metadata(item)
        if parsed is not None:
            found.append(parsed)
    return found


def parse_artists(payload: dict[str, object]) -> tuple[list[ArtistMetadata], bool | None]:
    """Return artists and whether this payload proves genres are present.

    ``None`` means the response had no artist objects to judge.
    """

    raw = payload.get("artists")
    if not isinstance(raw, list):
        return [], None
    found: list[ArtistMetadata] = []
    judged: bool | None = None
    for item in raw:
        if not isinstance(item, dict):
            continue
        identifier = item.get("id")
        name = item.get("name")
        if not isinstance(identifier, str) or not isinstance(name, str):
            continue
        if "genres" in item and isinstance(item.get("genres"), list):
            tags = [tag for tag in item["genres"] if isinstance(tag, str)]
            available = True
            genres: list[str] | None = tags
        else:
            available = False
            genres = None
        judged = available if judged is None else judged and available
        found.append(
            ArtistMetadata(
                id=identifier,
                name=name,
                genres=genres,
                genres_available=available,
            )
        )
    return found, judged


def _recent_item(item: dict[str, object]) -> RecentPlay | None:
    track = item.get("track")
    played_raw = item.get("played_at")
    if not isinstance(track, dict) or not isinstance(played_raw, str):
        return None
    name = track.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    played_at = _time(played_raw)
    if played_at is None:
        return None
    artists = track.get("artists")
    artist_name = None
    if isinstance(artists, list) and artists and isinstance(artists[0], dict):
        raw_name = artists[0].get("name")
        artist_name = raw_name if isinstance(raw_name, str) else None
    album = track.get("album")
    album_name = None
    if isinstance(album, dict) and isinstance(album.get("name"), str):
        album_name = album["name"]
    duration = track.get("duration_ms")
    context = item.get("context")
    context_type = None
    if isinstance(context, dict) and isinstance(context.get("type"), str):
        context_type = context["type"]
    uri = track.get("uri")
    identifier = track.get("id")
    return RecentPlay(
        played_at=played_at,
        track_id=identifier if isinstance(identifier, str) else None,
        track_name=name.strip(),
        track_uri=uri if isinstance(uri, str) and uri.startswith("spotify:") else None,
        artist_name=artist_name,
        album_name=album_name,
        duration_ms=duration if isinstance(duration, int) and duration >= 0 else None,
        context_type=context_type,
    )


def _track_metadata(item: dict[str, object]) -> TrackMetadata | None:
    identifier = item.get("id")
    name = item.get("name")
    if not isinstance(identifier, str) or not isinstance(name, str):
        return None
    uri = item.get("uri")
    duration = item.get("duration_ms")
    artist_ids: list[str] = []
    artists = item.get("artists")
    if isinstance(artists, list):
        for artist in artists:
            if isinstance(artist, dict) and isinstance(artist.get("id"), str):
                artist_ids.append(artist["id"])
    return TrackMetadata(
        id=identifier,
        name=name,
        uri=uri if isinstance(uri, str) else None,
        duration_ms=duration if isinstance(duration, int) else None,
        artist_ids=artist_ids,
    )


def _playlist_count(item: dict[str, object]) -> int | None:
    for key in ("items", "tracks"):
        block = item.get(key)
        if not isinstance(block, dict):
            continue
        total = block.get("total")
        if isinstance(total, int) and not isinstance(total, bool):
            return total
    return None


def _time(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
