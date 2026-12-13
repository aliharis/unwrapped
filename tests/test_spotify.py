"""Spotify client behaviour with a fake transport. No live credentials."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx

from unwrapped.config import load_settings, write_settings
from unwrapped.providers.spotify.client import SpotifyClient
from unwrapped.providers.spotify.credentials import CredentialStore, StoredToken
from unwrapped.services.sync import run_sync
from unwrapped.storage.database import Database


def _settings(home):
    settings = load_settings(home, spotify_client_id="a" * 32, timezone="UTC")
    write_settings(settings)
    return settings


def _store(settings, token="access-token"):
    store = CredentialStore(settings.paths)
    store.save(
        StoredToken(
            access_token=token,
            refresh_token="refresh-token",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            scope="user-read-recently-played",
        )
    )
    return store


def test_rate_limit_uses_retry_after_and_401_refreshes_once(isolated_home) -> None:
    settings = _settings(isolated_home)
    store = _store(settings)
    waits: list[float] = []
    calls = {"api": 0, "token": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "accounts.spotify.com":
            calls["token"] += 1
            assert "refresh-token" in request.content.decode()
            return httpx.Response(
                200,
                json={"access_token": "new-access", "expires_in": 3600, "token_type": "Bearer"},
            )
        calls["api"] += 1
        if calls["api"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        if request.headers["Authorization"] == "Bearer access-token":
            return httpx.Response(401, json={"error": {"message": "expired"}})
        return httpx.Response(200, json={"id": "user-1", "display_name": "Ada"})

    client = SpotifyClient(
        client_id=settings.spotify_client_id,
        store=store,
        transport=httpx.MockTransport(handler),
        sleeper=waits.append,
    )
    try:
        profile = client.profile()
    finally:
        client.close()
    assert profile.display_name == "Ada"
    assert waits == [0.0]
    assert calls["token"] == 1
    saved = store.load()
    assert saved is not None
    assert saved.access_token == "new-access"
    assert saved.refresh_token == "refresh-token"


def test_pagination_refuses_a_foreign_host(isolated_home) -> None:
    settings = _settings(isolated_home)
    store = _store(settings)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"items": [{"id": "p", "name": "List"}], "next": "https://evil.example/next"},
        )

    client = SpotifyClient(
        client_id=settings.spotify_client_id,
        store=store,
        transport=httpx.MockTransport(handler),
        sleeper=lambda _seconds: None,
    )
    try:
        import pytest

        from unwrapped.exceptions import ProviderError

        with pytest.raises(ProviderError, match=r"api\.spotify\.com"):
            client.playlists()
    finally:
        client.close()


def test_sync_does_not_treat_track_duration_as_listening_time(isolated_home) -> None:
    settings = _settings(isolated_home)
    store = _store(settings)
    played = {
        "items": [
            {
                "played_at": "2024-01-01T10:00:30.000Z",
                "context": {"type": "album"},
                "track": {
                    "id": "aaa",
                    "name": "Track A",
                    "uri": "spotify:track:aaa",
                    "duration_ms": 200_000,
                    "artists": [{"name": "Artist One", "id": "art"}],
                    "album": {"name": "Album X"},
                },
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/me"):
            return httpx.Response(200, json={"id": "user-1", "display_name": "Ada"})
        if "recently-played" in path:
            return httpx.Response(200, json=played)
        return httpx.Response(200, json={"items": []})

    client = SpotifyClient(
        client_id=settings.spotify_client_id,
        store=store,
        transport=httpx.MockTransport(handler),
        sleeper=lambda _seconds: None,
    )
    database = Database(settings.paths.database)
    result = run_sync(database, settings, store, enrich=False, client=client)
    client.close()
    assert result.events_added == 1
    from unwrapped import Unwrapped

    library = Unwrapped(isolated_home)
    assert library.stats().listening_time_ms is None
    assert library.stats().unmeasured_events == 1
    with database.session() as conn:
        row = conn.execute("SELECT ms_played FROM listening_events").fetchone()
    assert row is not None
    assert row[0] is None
