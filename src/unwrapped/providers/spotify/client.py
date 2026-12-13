"""Spotify Web API client.

Retries are bounded. HTTP 429 waits for ``Retry-After`` up to 60 seconds.
A 401 refreshes the access token once. Pagination URLs must stay on
``api.spotify.com``. Tokens are not included in errors.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx

from unwrapped.constants import SPOTIFY_API_BASE, SPOTIFY_TOKEN_URL
from unwrapped.exceptions import (
    AuthenticationError,
    AuthorizationError,
    EndpointUnavailable,
    ProviderError,
    RateLimitError,
)
from unwrapped.providers.spotify.auth import refresh_access_token
from unwrapped.providers.spotify.credentials import CredentialStore, StoredToken
from unwrapped.providers.spotify.models import (
    ArtistMetadata,
    PlaylistInfo,
    RecentPlay,
    TopItem,
    TrackMetadata,
    UserProfile,
    parse_artists,
    parse_playlists,
    parse_profile,
    parse_recent,
    parse_top,
    parse_tracks,
)

_RETRYABLE = {500, 502, 503, 504}


class SpotifyClient:
    """Authenticated calls for one Spotify user."""

    def __init__(
        self,
        *,
        client_id: str,
        store: CredentialStore,
        transport: httpx.BaseTransport | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        max_attempts: int = 4,
    ) -> None:
        self._client_id = client_id
        self._store = store
        self._sleeper = sleeper
        self._max_attempts = max_attempts
        timeout = httpx.Timeout(20.0, connect=10.0)
        self._http = httpx.Client(
            base_url=SPOTIFY_API_BASE,
            timeout=timeout,
            transport=transport,
            headers={"Accept": "application/json"},
        )
        self._token_http = httpx.Client(timeout=timeout, transport=transport)

    def close(self) -> None:
        self._http.close()
        self._token_http.close()

    def profile(self) -> UserProfile:
        try:
            return parse_profile(self.get("/me"))
        except ValueError as exc:
            raise ProviderError("Spotify returned a profile without an id.") from exc

    def recently_played(self, *, after_ms: int | None = None, limit: int = 50) -> list[RecentPlay]:
        params = {"limit": str(max(1, min(limit, 50)))}
        if after_ms is not None:
            params["after"] = str(after_ms)
        return parse_recent(self.get("/me/player/recently-played", params))

    def top(self, kind: str, time_range: str, *, limit: int = 20) -> list[TopItem]:
        if kind not in {"artists", "tracks"}:
            raise ProviderError("Top items must be artists or tracks.")
        payload = self.get(
            f"/me/top/{kind}",
            {"time_range": time_range, "limit": str(max(1, min(limit, 50)))},
        )
        return parse_top(payload, kind=kind)

    def playlists(self, *, page_limit: int = 10) -> list[PlaylistInfo]:
        items = self.collect("/me/playlists", {"limit": "50"}, page_limit=page_limit)
        return parse_playlists(items)

    def track_metadata(self, ids: list[str]) -> list[TrackMetadata]:
        found: list[TrackMetadata] = []
        for chunk in _chunks(ids, 50):
            payload = self.get("/tracks", {"ids": ",".join(chunk)})
            found.extend(parse_tracks(payload))
        return found

    def artist_metadata(self, ids: list[str]) -> tuple[list[ArtistMetadata], bool]:
        """Fetch artists until a response omits genres, then stop.

        The boolean is whether Spotify included a genres field.
        """

        found: list[ArtistMetadata] = []
        available = False
        for chunk in _chunks(ids, 50):
            payload = self.get("/artists", {"ids": ",".join(chunk)})
            batch, judged = parse_artists(payload)
            found.extend(batch)
            if judged is True:
                available = True
            if judged is False:
                return found, False
        return found, available

    def get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        return self._send("GET", path, params=params)

    def get_url(self, url: str) -> dict[str, Any]:
        return self._send("GET", self._safe_next(url))

    def collect(
        self,
        path: str,
        params: dict[str, str],
        *,
        page_limit: int = 10,
    ) -> list[dict[str, Any]]:
        page = self.get(path, params)
        items: list[dict[str, Any]] = []
        for _ in range(page_limit):
            batch = page.get("items")
            if isinstance(batch, list):
                items.extend(item for item in batch if isinstance(item, dict))
            nxt = page.get("next")
            if not isinstance(nxt, str) or not nxt:
                break
            page = self.get_url(nxt)
        return items

    def _send(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        refreshed = False
        network_error: httpx.TransportError | None = None
        for attempt in range(self._max_attempts):
            try:
                response = self._http.request(
                    method,
                    path,
                    params=params,
                    headers={"Authorization": f"Bearer {self._access_token()}"},
                )
            except httpx.TransportError as exc:
                network_error = exc
                if attempt + 1 == self._max_attempts:
                    break
                self._sleeper(float(min(2**attempt, 8)))
                continue
            if response.status_code == 401:
                if refreshed:
                    raise AuthenticationError("Spotify rejected the access token. Run unwrapped auth login.")
                self._refresh()
                refreshed = True
                continue
            if response.status_code == 429:
                if attempt + 1 == self._max_attempts:
                    raise RateLimitError(
                        "Spotify rate-limited this request and the retry budget was used up. "
                        "Wait a minute and run the command again."
                    )
                self._sleeper(_retry_after(response))
                continue
            if response.status_code in _RETRYABLE:
                if attempt + 1 == self._max_attempts:
                    raise ProviderError(
                        f"Spotify returned HTTP {response.status_code} after "
                        f"{self._max_attempts} attempts. Try again shortly."
                    )
                self._sleeper(float(min(2**attempt, 8)))
                continue
            if response.status_code == 403:
                detail = _api_message(response, "Spotify refused this request")
                raise AuthorizationError(
                    f"{detail} On Spotify's Personal tier the account must be Premium and "
                    "allowed on this app. Check the scopes, then run unwrapped auth login."
                )
            if response.status_code == 404:
                raise EndpointUnavailable("Spotify does not offer this endpoint to this application (HTTP 404).")
            if response.status_code >= 400:
                raise ProviderError(_api_message(response, "Spotify request failed"))
            return _json_object(response)
        raise ProviderError(
            "Could not reach Spotify. Check the network and try again."
            + (f" Details: {network_error}" if network_error else "")
        )

    def _access_token(self) -> str:
        stored = self._store.load()
        if stored is None:
            raise AuthenticationError(
                "Spotify is not connected. Run unwrapped auth login, or import extended "
                "streaming history without an API connection."
            )
        if stored.expires_at <= datetime.now(UTC) + timedelta(seconds=60):
            stored = self._refresh()
        return stored.access_token

    def _refresh(self) -> StoredToken:
        stored = self._store.load()
        if stored is None or not stored.refresh_token:
            raise AuthenticationError("Spotify is not connected. Run unwrapped auth login.")
        refreshed = refresh_access_token(
            client_id=self._client_id,
            refresh_token=stored.refresh_token,
            http=self._token_http,
        )
        self._store.save(refreshed)
        return refreshed

    @staticmethod
    def _safe_next(url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "api.spotify.com":
            raise ProviderError(
                "Spotify returned a pagination URL outside api.spotify.com. Unwrapped refused to follow it."
            )
        if url.startswith(SPOTIFY_TOKEN_URL):
            raise ProviderError("Refusing to send the access token to the token endpoint.")
        return url


def _retry_after(response: httpx.Response) -> float:
    raw = response.headers.get("Retry-After", "1")
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 1.0
    return min(max(seconds, 0.0), 60.0)


def _api_message(response: httpx.Response, fallback: str) -> str:
    try:
        payload = response.json()
    except ValueError:
        return f"{fallback} (HTTP {response.status_code})."
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return f"{error['message']} (HTTP {response.status_code})."
        if isinstance(error, str) and error:
            return f"{error} (HTTP {response.status_code})."
    return f"{fallback} (HTTP {response.status_code})."


def _json_object(response: httpx.Response) -> dict[str, Any]:
    if response.status_code == 204 or not response.content:
        return {}
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError(f"Spotify returned a response that was not JSON (HTTP {response.status_code}).") from exc
    if not isinstance(payload, dict):
        raise ProviderError("Spotify returned an unexpected response.")
    return payload


def _chunks(values: list[str], size: int) -> list[list[str]]:
    unique: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value and value not in seen:
            seen.add(value)
            unique.append(value)
    return [unique[index : index + size] for index in range(0, len(unique), size)]
