"""Spotify OAuth 2.0 Authorization Code with PKCE for a local CLI.

There is no client secret. The loopback redirect is the only supported flow.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import webbrowser
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from unwrapped.config import Settings
from unwrapped.constants import SPOTIFY_AUTH_URL, SPOTIFY_SCOPES, SPOTIFY_TOKEN_URL
from unwrapped.exceptions import AuthenticationError, ConfigError
from unwrapped.providers.spotify.credentials import (
    CredentialStore,
    StoredToken,
    loads_mapping,
    token_from_payload,
)

_SUCCESS = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Unwrapped</title>
<style>
body { font-family: Georgia, serif; background: #f3efe6; color: #1c1916;
       margin: 0; min-height: 100vh; display: grid; place-items: center; }
main { max-width: 28rem; padding: 2rem; }
</style></head>
<body><main><h1>You are signed in.</h1>
<p>Return to the terminal. You can close this window.</p></main></body></html>
"""


def pkce_verifier() -> str:
    """43 to 128 unreserved characters, as required by RFC 7636."""

    token = secrets.token_urlsafe(64)
    cleaned = "".join(character for character in token if character.isalnum() or character in "-._~")
    if len(cleaned) < 43:
        cleaned = secrets.token_hex(32)
    return cleaned[:128]


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def new_state() -> str:
    return secrets.token_urlsafe(32)


def authorize_url(*, client_id: str, redirect_uri: str, challenge: str, state: str) -> str:
    query = urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "state": state,
            "scope": " ".join(SPOTIFY_SCOPES),
        }
    )
    return f"{SPOTIFY_AUTH_URL}?{query}"


def parse_callback(url: str, expected_state: str) -> str:
    """Return the authorisation code, or raise if state does not match."""

    parsed = urlparse(url if "://" in url else f"http://127.0.0.1{url}")
    query = parse_qs(parsed.query)
    error = _first(query, "error")
    if error:
        description = _first(query, "error_description") or error
        raise AuthenticationError(
            f"Spotify did not grant access ({description}). Run unwrapped auth login to try again."
        )
    state = _first(query, "state")
    if not state or not hmac.compare_digest(state, expected_state):
        raise AuthenticationError(
            "The Spotify login response did not match this session. Run unwrapped auth login again."
        )
    code = _first(query, "code")
    if not code:
        raise AuthenticationError("Spotify did not return an authorisation code. Run unwrapped auth login again.")
    return code


def login(
    settings: Settings,
    store: CredentialStore,
    *,
    open_browser: bool = True,
    timeout: float = 180,
    opener: Callable[[str], object] | None = None,
    pasted_url: str | None = None,
    prompter: Callable[[str], str] | None = None,
    http: httpx.Client | None = None,
) -> None:
    """Run the browser login and store the resulting tokens."""

    if not settings.spotify_client_id:
        raise ConfigError(
            "Spotify client_id is not set. Create a Spotify app, then run "
            "`unwrapped config set spotify.client_id YOUR_CLIENT_ID`. "
            "See the README for the redirect URI to register."
        )
    verifier = pkce_verifier()
    state = new_state()
    url = authorize_url(
        client_id=settings.spotify_client_id,
        redirect_uri=settings.spotify_redirect_uri,
        challenge=pkce_challenge(verifier),
        state=state,
    )
    if pasted_url is not None:
        redirected = pasted_url
    elif open_browser:
        redirected = _capture(settings.spotify_redirect_uri, url, timeout=timeout, opener=opener)
    else:
        prompt = prompter or input
        print_url = opener or _print_url
        print_url(url)
        redirected = prompt("Paste the full redirect URL: ").strip()
    code = parse_callback(redirected, state)
    tokens = exchange_code(
        client_id=settings.spotify_client_id,
        redirect_uri=settings.spotify_redirect_uri,
        code=code,
        verifier=verifier,
        http=http,
    )
    store.save(tokens)


def exchange_code(
    *,
    client_id: str,
    redirect_uri: str,
    code: str,
    verifier: str,
    http: httpx.Client | None = None,
) -> StoredToken:
    return _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
        },
        previous="",
        http=http,
    )


def refresh_access_token(
    *,
    client_id: str,
    refresh_token: str,
    http: httpx.Client | None = None,
) -> StoredToken:
    return _token_request(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
        },
        previous=refresh_token,
        http=http,
    )


def _token_request(
    form: dict[str, str],
    *,
    previous: str,
    http: httpx.Client | None,
) -> StoredToken:
    owns = http is None
    client = http or httpx.Client(timeout=httpx.Timeout(20.0, connect=10.0))
    try:
        try:
            response = client.post(SPOTIFY_TOKEN_URL, data=form)
        except httpx.TransportError as exc:
            raise AuthenticationError(
                "Could not reach Spotify to finish login. Check the network and run unwrapped auth login again."
            ) from exc
    finally:
        if owns:
            client.close()
    if response.status_code >= 400:
        raise AuthenticationError(_token_failure(response))
    payload = loads_mapping(response.text)
    return token_from_payload(payload, now=datetime.now(UTC), previous=previous)


def _token_failure(response: httpx.Response) -> str:
    fallback = f"Spotify rejected the login request (HTTP {response.status_code})."
    try:
        payload = response.json()
    except ValueError:
        return f"{fallback} Run unwrapped auth login again."
    if isinstance(payload, dict):
        description = payload.get("error_description") or payload.get("error")
        if isinstance(description, str) and description:
            return (
                f"Spotify rejected the login request: {description}. "
                "Check the client ID and redirect URI, then run unwrapped auth login again."
            )
    return f"{fallback} Run unwrapped auth login again."


def _capture(
    redirect_uri: str,
    url: str,
    *,
    timeout: float,
    opener: Callable[[str], object] | None,
) -> str:
    parsed = urlparse(redirect_uri)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    path = parsed.path or "/"
    if port is None:
        raise ConfigError("spotify.redirect_uri must include a port.")
    try:
        server = _CallbackServer((host, port), _Handler, expected_path=path, timeout_seconds=timeout)
    except OSError as exc:
        raise AuthenticationError(
            f"Could not listen on {redirect_uri}. Another program is using that port. "
            "Set a different loopback redirect URI with "
            "`unwrapped config set spotify.redirect_uri http://127.0.0.1:8766/callback` "
            "and register the same URI in the Spotify dashboard."
        ) from exc
    open_url = opener or webbrowser.open
    with server:
        open_url(url)
        server.handle_request()
    if server.captured is None:
        raise AuthenticationError("Timed out waiting for Spotify to redirect back. Run unwrapped auth login again.")
    return server.captured


class _CallbackServer(HTTPServer):
    def __init__(
        self,
        address: tuple[str, int],
        handler: type[BaseHTTPRequestHandler],
        *,
        expected_path: str,
        timeout_seconds: float,
    ) -> None:
        super().__init__(address, handler)
        self.expected_path = expected_path
        self.timeout = timeout_seconds
        self.captured: str | None = None

    def handle_timeout(self) -> None:
        self.captured = None


class _Handler(BaseHTTPRequestHandler):
    server: _CallbackServer

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != self.server.expected_path:
            body = b"Not found"
            self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.server.captured = self.path
        body = _SUCCESS.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def _first(query: dict[str, list[str]], key: str) -> str:
    values = query.get(key) or []
    return values[0] if values else ""


def _print_url(url: str) -> None:
    print(url)
