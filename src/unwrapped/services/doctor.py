"""Environment checks for ``unwrapped doctor``."""

from __future__ import annotations

import sys

from unwrapped.config import Settings
from unwrapped.exceptions import DatabaseError, UnwrappedError
from unwrapped.providers.spotify.credentials import CredentialStore
from unwrapped.services.results import DoctorCheck
from unwrapped.storage.database import Database


def run_doctor(settings: Settings, database: Database, store: CredentialStore) -> list[DoctorCheck]:
    checks = [
        _python(),
        _home(settings),
        _database(database),
        _client_id(settings),
        _credentials(store),
        _credential_backend(store),
    ]
    return checks


def _check(name: str, status: str, detail: str) -> DoctorCheck:
    return DoctorCheck(name=name, status=status, detail=detail)


def _python() -> DoctorCheck:
    version = sys.version.split()[0]
    major, minor = sys.version_info[:2]
    if (major, minor) >= (3, 12):
        return _check("python", "ok", f"Python {version}")
    detail = f"Python {version} is installed. Unwrapped needs 3.12 or newer."
    return _check("python", "fail", detail)


def _home(settings: Settings) -> DoctorCheck:
    try:
        settings.paths.ensure()
        probe = settings.paths.home / ".write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        return _check("home", "fail", f"Cannot write to {settings.paths.home}: {exc}")
    return _check("home", "ok", str(settings.paths.home))


def _database(database: Database) -> DoctorCheck:
    try:
        version = database.schema_version()
    except (DatabaseError, UnwrappedError) as exc:
        return _check("database", "fail", str(exc))
    except OSError as exc:
        return _check("database", "fail", f"Could not open the database: {exc}")
    return _check("database", "ok", f"schema version {version}")


def _client_id(settings: Settings) -> DoctorCheck:
    if settings.spotify_client_id:
        return _check(
            "spotify_client_id",
            "ok",
            "A Spotify client ID is configured. History import does not need it.",
        )
    return _check(
        "spotify_client_id",
        "warn",
        "No Spotify client ID. You can still import extended streaming history. "
        "Set one with `unwrapped config set spotify.client_id` before unwrapped auth login.",
    )


def _credentials(store: CredentialStore) -> DoctorCheck:
    token = store.load()
    if token is None:
        return _check(
            "spotify_auth",
            "warn",
            "Not logged in to Spotify. Listening time comes from imported history.",
        )
    return _check(
        "spotify_auth",
        "ok",
        f"A refresh token is stored. Access expires at {token.expires_at.isoformat()}.",
    )


def _credential_backend(store: CredentialStore) -> DoctorCheck:
    store.load()
    if store.using_file:
        return _check(
            "credentials",
            "warn",
            "Tokens use the local credentials file because the keyring is disabled or unavailable. "
            "The file is restricted to the current user where the operating system allows it.",
        )
    return _check("credentials", "ok", "Tokens use the operating-system keyring.")
