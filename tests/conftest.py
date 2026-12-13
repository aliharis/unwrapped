"""Keep tests off the real home directory and the system keyring."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("UNWRAPPED_HOME", str(home))
    monkeypatch.setenv("UNWRAPPED_DISABLE_KEYRING", "1")
    monkeypatch.setenv("UNWRAPPED_TIMEZONE", "UTC")
    for name in (
        "UNWRAPPED_SPOTIFY_CLIENT_ID",
        "UNWRAPPED_SPOTIFY_REDIRECT_URI",
        "UNWRAPPED_SYNC_INTERVAL_MINUTES",
        "UNWRAPPED_EXPORT_FORMAT",
        "UNWRAPPED_REPORT_THEME",
    ):
        monkeypatch.delenv(name, raising=False)
    return home
