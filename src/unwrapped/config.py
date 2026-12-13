"""TOML configuration.

Precedence, from highest to lowest:

1. Arguments passed to :func:`load_settings`.
2. Environment variables.
3. ``config.toml`` in the application home.
4. Built-in defaults.

Spotify access tokens are never read from this file.
"""

from __future__ import annotations

import os
import re
import tomllib
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from unwrapped.exceptions import ConfigError
from unwrapped.paths import AppPaths, resolve_home

_CLIENT_ID = re.compile(r"^[A-Za-z0-9]{32}$")
_THEMES = {"auto", "light", "dark"}
_FORMATS = {"csv", "json", "parquet"}

ENV_TIMEZONE = "UNWRAPPED_TIMEZONE"
ENV_CLIENT_ID = "UNWRAPPED_SPOTIFY_CLIENT_ID"
ENV_REDIRECT = "UNWRAPPED_SPOTIFY_REDIRECT_URI"
ENV_INTERVAL = "UNWRAPPED_SYNC_INTERVAL_MINUTES"
ENV_FORMAT = "UNWRAPPED_EXPORT_FORMAT"
ENV_THEME = "UNWRAPPED_REPORT_THEME"


class Settings(BaseModel):
    """Resolved configuration for one Unwrapped home directory."""

    model_config = ConfigDict(extra="forbid")

    timezone: str = "UTC"
    spotify_client_id: str = ""
    spotify_redirect_uri: str = "http://127.0.0.1:8765/callback"
    sync_interval_minutes: int = Field(default=15, ge=1, le=24 * 60)
    export_format: str = "csv"
    report_theme: str = "auto"
    home: Path
    config_path: Path

    @property
    def paths(self) -> AppPaths:
        return AppPaths(self.home)


def load_settings(
    home: Path | None = None,
    *,
    timezone: str | None = None,
    spotify_client_id: str | None = None,
    spotify_redirect_uri: str | None = None,
    sync_interval_minutes: int | None = None,
    export_format: str | None = None,
    report_theme: str | None = None,
) -> Settings:
    """Load, merge, and validate configuration."""

    resolved_home = resolve_home(home)
    config_path = resolved_home / "config.toml"
    file_values = _read_file(config_path)
    merged = {
        "timezone": file_values.get("timezone", "UTC"),
        "spotify_client_id": file_values.get("spotify_client_id", ""),
        "spotify_redirect_uri": file_values.get(
            "spotify_redirect_uri",
            "http://127.0.0.1:8765/callback",
        ),
        "sync_interval_minutes": file_values.get("sync_interval_minutes", 15),
        "export_format": file_values.get("export_format", "csv"),
        "report_theme": file_values.get("report_theme", "auto"),
    }
    _apply_env(merged)
    overrides = {
        "timezone": timezone,
        "spotify_client_id": spotify_client_id,
        "spotify_redirect_uri": spotify_redirect_uri,
        "sync_interval_minutes": sync_interval_minutes,
        "export_format": export_format,
        "report_theme": report_theme,
    }
    for key, value in overrides.items():
        if value is not None:
            merged[key] = value
    try:
        settings = Settings.model_validate({**merged, "home": resolved_home, "config_path": config_path})
    except ValidationError as exc:
        raise ConfigError(_format_validation(exc, config_path)) from exc
    _validate_semantics(settings)
    return settings


def write_settings(settings: Settings) -> None:
    """Rewrite ``config.toml`` from resolved non-secret settings."""

    settings.paths.home.mkdir(parents=True, exist_ok=True)
    settings.config_path.write_text(render_config(settings), encoding="utf-8")


def render_config(settings: Settings) -> str:
    client_id = settings.spotify_client_id
    return (
        "# Unwrapped configuration.\n"
        "# Precedence: explicit arguments, environment variables, this file, defaults.\n"
        "# Do not put Spotify tokens or a client secret in this file.\n"
        "\n"
        "[general]\n"
        f'timezone = "{settings.timezone}"\n'
        "\n"
        "[spotify]\n"
        f'client_id = "{client_id}"\n'
        f'redirect_uri = "{settings.spotify_redirect_uri}"\n'
        "\n"
        "[sync]\n"
        f"interval_minutes = {settings.sync_interval_minutes}\n"
        "\n"
        "[export]\n"
        f'default_format = "{settings.export_format}"\n'
        "\n"
        "[report]\n"
        f'theme = "{settings.report_theme}"\n'
    )


def system_timezone() -> str:
    tzinfo = datetime.now().astimezone().tzinfo
    key = getattr(tzinfo, "key", None)
    if isinstance(key, str):
        try:
            ZoneInfo(key)
        except ZoneInfoNotFoundError:
            return "UTC"
        return key
    return "UTC"


def validate_redirect_uri(uri: str) -> None:
    parsed = urlparse(uri)
    host = parsed.hostname
    if parsed.scheme != "http" or host not in {"127.0.0.1", "localhost"}:
        raise ConfigError(
            "spotify.redirect_uri must be an http loopback address such as "
            "http://127.0.0.1:8765/callback. Register that exact URI in the "
            "Spotify developer dashboard."
        )
    if parsed.port is None:
        raise ConfigError("spotify.redirect_uri must include a port, for example http://127.0.0.1:8765/callback.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ConfigError(
            "spotify.redirect_uri must be a plain loopback URL without a query, fragment, or embedded credentials."
        )


def _read_file(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {}
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Could not read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(
            f"Could not parse {path}: {exc}. Fix the file or run `unwrapped init` in an empty home directory."
        ) from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must be a TOML document of tables.")
    general = _table(raw, "general", path)
    spotify = _table(raw, "spotify", path)
    sync = _table(raw, "sync", path)
    export = _table(raw, "export", path)
    report = _table(raw, "report", path)
    values: dict[str, object] = {}
    if "timezone" in general:
        values["timezone"] = general["timezone"]
    if "client_id" in spotify:
        values["spotify_client_id"] = spotify["client_id"]
    if "redirect_uri" in spotify:
        values["spotify_redirect_uri"] = spotify["redirect_uri"]
    if "interval_minutes" in sync:
        values["sync_interval_minutes"] = sync["interval_minutes"]
    if "default_format" in export:
        values["export_format"] = export["default_format"]
    if "theme" in report:
        values["report_theme"] = report["theme"]
    return values


def _table(raw: dict[str, object], name: str, path: Path) -> dict[str, object]:
    value = raw.get(name, {})
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"[{name}] in {path} must be a table.")
    return value


def _apply_env(merged: dict[str, object]) -> None:
    mapping = {
        ENV_TIMEZONE: "timezone",
        ENV_CLIENT_ID: "spotify_client_id",
        ENV_REDIRECT: "spotify_redirect_uri",
        ENV_FORMAT: "export_format",
        ENV_THEME: "report_theme",
    }
    for env_name, key in mapping.items():
        value = os.environ.get(env_name)
        if value is not None and value != "":
            merged[key] = value
    interval = os.environ.get(ENV_INTERVAL)
    if interval is not None and interval != "":
        try:
            merged["sync_interval_minutes"] = int(interval)
        except ValueError as exc:
            raise ConfigError(f"{ENV_INTERVAL} must be a whole number of minutes, got {interval!r}.") from exc


def _validate_semantics(settings: Settings) -> None:
    try:
        ZoneInfo(settings.timezone)
    except ZoneInfoNotFoundError as exc:
        raise ConfigError(
            f"Timezone {settings.timezone!r} is not a recognised IANA name. "
            "Example: Europe/London. Edit "
            f"{settings.config_path} or set {ENV_TIMEZONE}."
        ) from exc
    for label, value in (
        ("timezone", settings.timezone),
        ("spotify.client_id", settings.spotify_client_id),
        ("spotify.redirect_uri", settings.spotify_redirect_uri),
    ):
        if '"' in value or "\n" in value or "\r" in value:
            raise ConfigError(f"{label} contains a character that cannot be stored in config.toml.")
    client_id = settings.spotify_client_id.strip()
    if client_id and not _CLIENT_ID.fullmatch(client_id):
        raise ConfigError(
            "spotify.client_id must be the 32-character public client ID from the "
            "Spotify dashboard. Do not paste a client secret, access token, or "
            "refresh token into config.toml."
        )
    validate_redirect_uri(settings.spotify_redirect_uri)
    if settings.export_format not in _FORMATS:
        raise ConfigError("export.default_format must be csv, json, or parquet.")
    if settings.report_theme not in _THEMES:
        raise ConfigError("report.theme must be auto, light, or dark.")


def _format_validation(exc: ValidationError, path: Path) -> str:
    parts: list[str] = []
    for error in exc.errors():
        loc = ".".join(str(item) for item in error["loc"])
        parts.append(f"{loc}: {error['msg']}")
    detail = "; ".join(parts) if parts else "invalid configuration"
    return f"Invalid configuration in {path}: {detail}."
