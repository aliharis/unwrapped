"""Credential storage.

The operating-system keyring is preferred. ``UNWRAPPED_DISABLE_KEYRING=1`` forces
the permission-restricted file fallback, which tests and CI use so they never
touch the developer's real keychain. Tokens are never written to DuckDB,
``config.toml``, or log messages.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from unwrapped.exceptions import AuthenticationError
from unwrapped.paths import AppPaths

_SERVICE = "unwrapped"
_ACCOUNT = "spotify-oauth"


class StoredToken(BaseModel):
    """OAuth token set. ``repr`` is redacted on purpose."""

    model_config = ConfigDict(extra="forbid")

    access_token: str
    refresh_token: str
    expires_at: datetime
    scope: str = ""

    def __repr__(self) -> str:
        return "StoredToken(redacted)"

    def __str__(self) -> str:
        return "StoredToken(redacted)"


class CredentialStore:
    """Load and replace the Spotify token set for one Unwrapped home."""

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.using_file = _keyring_disabled()

    def load(self) -> StoredToken | None:
        if not _keyring_disabled():
            stored = _keyring_get()
            if stored is not None:
                self.using_file = False
                return stored
        return _read_file(self.paths.credentials_file)

    def save(self, token: StoredToken) -> None:
        payload = token.model_dump_json()
        if not _keyring_disabled():
            try:
                _keyring_set(payload)
            except AuthenticationError:
                self.using_file = True
                _write_file(self.paths.credentials_file, payload)
                return
            self.using_file = False
            if self.paths.credentials_file.exists():
                self.paths.credentials_file.unlink()
            return
        self.using_file = True
        _write_file(self.paths.credentials_file, payload)

    def clear(self) -> None:
        if not _keyring_disabled():
            _keyring_delete()
        if self.paths.credentials_file.exists():
            self.paths.credentials_file.unlink()


def _keyring_disabled() -> bool:
    value = os.environ.get("UNWRAPPED_DISABLE_KEYRING", "").strip().lower()
    return value in {"1", "true", "yes"}


def _keyring_get() -> StoredToken | None:
    try:
        import keyring
        from keyring.errors import KeyringError
    except ImportError as exc:
        raise AuthenticationError(
            "The keyring package is not installed, so Unwrapped cannot store Spotify tokens. "
            "Reinstall Unwrapped, or set UNWRAPPED_DISABLE_KEYRING=1 to use the local file fallback."
        ) from exc
    try:
        raw = keyring.get_password(_SERVICE, _ACCOUNT)
    except KeyringError as exc:
        raise AuthenticationError(
            "The system keyring could not be read. Set UNWRAPPED_DISABLE_KEYRING=1 "
            "to store tokens in a permission-restricted file under the Unwrapped home, "
            f"then run unwrapped auth login again. Details: {exc}"
        ) from exc
    if not raw:
        return None
    return _parse(raw)


def _keyring_set(payload: str) -> None:
    try:
        import keyring
        from keyring.errors import KeyringError
    except ImportError as exc:
        raise AuthenticationError("The keyring package is not installed.") from exc
    try:
        keyring.set_password(_SERVICE, _ACCOUNT, payload)
    except KeyringError as exc:
        raise AuthenticationError(str(exc)) from exc


def _keyring_delete() -> None:
    try:
        import keyring
        from keyring.errors import KeyringError, PasswordDeleteError
    except ImportError:
        return
    try:
        keyring.delete_password(_SERVICE, _ACCOUNT)
    except PasswordDeleteError:
        return
    except KeyringError as exc:
        raise AuthenticationError(f"Could not remove the Spotify token from the system keyring: {exc}") from exc


def _parse(raw: str) -> StoredToken:
    try:
        return StoredToken.model_validate_json(raw)
    except ValueError as exc:
        raise AuthenticationError(
            "Stored Spotify credentials could not be read. Run unwrapped auth logout, then unwrapped auth login."
        ) from exc


def _read_file(path: Path) -> StoredToken | None:
    if not path.is_file():
        return None
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise AuthenticationError(f"Could not read {path.name}: {exc}") from exc
    return _parse(raw)


def _write_file(path: Path, payload: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as exc:
        raise AuthenticationError(f"Could not write {path.name}: {exc}") from exc
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            descriptor = -1
    except OSError as exc:
        raise AuthenticationError(f"Could not write {path.name}: {exc}") from exc
    finally:
        if descriptor != -1:
            os.close(descriptor)
    try:
        os.chmod(path, 0o600)
    except OSError:
        return


def token_from_payload(payload: dict[str, object], *, now: datetime, previous: str) -> StoredToken:
    """Build a token set from a Spotify token response without logging it."""

    access = payload.get("access_token")
    if not isinstance(access, str) or not access:
        raise AuthenticationError("Spotify did not return an access token. Run unwrapped auth login.")
    refresh = payload.get("refresh_token")
    refresh_token = refresh if isinstance(refresh, str) and refresh else previous
    if not refresh_token:
        raise AuthenticationError("Spotify did not return a refresh token. Run unwrapped auth login again.")
    seconds = _expires_in(payload.get("expires_in", 3600))
    scope = payload.get("scope", "")
    from datetime import timedelta

    return StoredToken(
        access_token=access,
        refresh_token=refresh_token,
        expires_at=now + timedelta(seconds=max(seconds, 0)),
        scope=scope if isinstance(scope, str) else "",
    )


def _expires_in(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise AuthenticationError("Spotify returned an invalid token expiry.")
    try:
        return max(int(value), 0)
    except ValueError as exc:
        raise AuthenticationError("Spotify returned an invalid token expiry.") from exc


def loads_mapping(raw: str) -> dict[str, object]:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AuthenticationError("Spotify returned a response that was not JSON.") from exc
    if not isinstance(parsed, dict):
        raise AuthenticationError("Spotify returned an unexpected token response.")
    return parsed
