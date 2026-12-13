"""Platform directories for the local Unwrapped home."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import platformdirs


def resolve_home(explicit: Path | None = None) -> Path:
    """Return the application home directory.

    ``UNWRAPPED_HOME`` overrides the platform default. The directory is not
    created here.
    """

    if explicit is not None:
        return explicit.expanduser().absolute()
    env = os.environ.get("UNWRAPPED_HOME")
    if env:
        return Path(env).expanduser().absolute()
    return Path(platformdirs.user_data_dir("unwrapped", appauthor=False, ensure_exists=False))


@dataclass(frozen=True)
class AppPaths:
    home: Path

    @property
    def config_file(self) -> Path:
        return self.home / "config.toml"

    @property
    def database(self) -> Path:
        return self.home / "unwrapped.duckdb"

    @property
    def exports(self) -> Path:
        return self.home / "exports"

    @property
    def reports(self) -> Path:
        return self.home / "reports"

    @property
    def logs(self) -> Path:
        return self.home / "logs"

    @property
    def log_file(self) -> Path:
        return self.logs / "unwrapped.log"

    @property
    def credentials_file(self) -> Path:
        return self.home / "credentials.json"

    def ensure(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        self.exports.mkdir(parents=True, exist_ok=True)
        self.reports.mkdir(parents=True, exist_ok=True)
        self.logs.mkdir(parents=True, exist_ok=True)
