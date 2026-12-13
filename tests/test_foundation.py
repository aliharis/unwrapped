"""Configuration, date filters, parsing, and archive safety."""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from unwrapped.config import load_settings, write_settings
from unwrapped.exceptions import ConfigError, HistoryImportError, PeriodError
from unwrapped.periods import resolve_period
from unwrapped.providers.spotify.auth import parse_callback, pkce_challenge, pkce_verifier
from unwrapped.providers.spotify.history import parse_history_text
from unwrapped.services.archive import _assert_safe_name, iter_sources


def test_conflicting_periods_are_rejected() -> None:
    with pytest.raises(PeriodError, match="only one date filter"):
        resolve_period("UTC", year=2026, month="2026-12")


def test_leap_day_and_invalid_day() -> None:
    period = resolve_period("UTC", from_date="2024-02-29", to_date="2024-02-29")
    assert period.start == datetime(2024, 2, 29, tzinfo=UTC)
    assert period.end == datetime(2024, 3, 1, tzinfo=UTC)
    with pytest.raises(PeriodError):
        resolve_period("UTC", from_date="2025-02-29", to_date="2025-02-29")


def test_last_window_includes_today() -> None:
    period = resolve_period("UTC", last="1d", today=date(2026, 12, 13))
    assert period.start == datetime(2026, 12, 13, tzinfo=UTC)
    assert period.end == datetime(2026, 12, 14, tzinfo=UTC)


def test_year_bounds_follow_the_time_zone() -> None:
    period = resolve_period("America/New_York", year=2024)
    assert period.start == datetime(2024, 1, 1, 5, tzinfo=UTC)
    assert period.end == datetime(2025, 1, 1, 5, tzinfo=UTC)


def test_env_overrides_file(isolated_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load_settings(isolated_home, timezone="UTC")
    write_settings(settings)
    monkeypatch.setenv("UNWRAPPED_TIMEZONE", "Europe/London")
    loaded = load_settings(isolated_home)
    assert loaded.timezone == "Europe/London"


def test_client_secret_shape_is_rejected(isolated_home: Path) -> None:
    with pytest.raises(ConfigError, match="32-character"):
        load_settings(isolated_home, spotify_client_id="not-a-client-id")


def test_redirect_must_be_loopback(isolated_home: Path) -> None:
    with pytest.raises(ConfigError, match="loopback"):
        load_settings(isolated_home, spotify_redirect_uri="https://example.com/callback")


def test_extended_and_legacy_history_parse() -> None:
    extended = parse_history_text(
        json.dumps(
            [
                {
                    "ts": "2024-05-01T12:00:00Z",
                    "ms_played": 1000,
                    "master_metadata_track_name": "青い窓",
                    "master_metadata_album_artist_name": "Yuna Mori",
                    "ip_addr": "203.0.113.9",
                }
            ]
        ),
        label="extended.json",
    )
    assert extended.plays[0].track_name == "青い窓"
    assert extended.plays[0].ms_played == 1000
    assert not hasattr(extended.plays[0], "ip_addr")
    legacy = parse_history_text(
        json.dumps(
            [
                {
                    "endTime": "2020-01-02 03:04",
                    "artistName": "Artist",
                    "trackName": "Song",
                    "msPlayed": 5000,
                }
            ]
        ),
        label="legacy.json",
    )
    assert legacy.plays[0].timestamp_semantics == "end_assumed_utc"
    assert legacy.plays[0].played_at == datetime(2020, 1, 2, 3, 4, tzinfo=UTC)


def test_non_history_json_is_empty() -> None:
    outcome = parse_history_text('{"open": "info"}', label="Identity.json")
    assert outcome.plays == []


def test_zip_slip_is_refused(tmp_path: Path) -> None:
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("../evil.json", "[]")
    with pytest.raises(HistoryImportError, match="unsafe"):
        list(iter_sources(archive))
    with pytest.raises(HistoryImportError):
        _assert_safe_name("..\\evil.json")


def test_pkce_challenge_is_unpadded_and_state_must_match() -> None:
    verifier = pkce_verifier()
    challenge = pkce_challenge(verifier)
    assert "=" not in challenge
    assert 43 <= len(challenge) <= 128
    code = parse_callback("http://127.0.0.1:8765/callback?code=abc&state=ok", "ok")
    assert code == "abc"
    with pytest.raises(Exception, match="did not match"):
        parse_callback("http://127.0.0.1:8765/callback?code=abc&state=nope", "ok")
