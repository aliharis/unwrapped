"""Import deduplication and analytics on a known fixture."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from tests.support import write_history

from unwrapped import Unwrapped
from unwrapped.exceptions import HistoryImportError
from unwrapped.library import Unwrapped as Library


def test_tiny_history_totals(isolated_home: Path, tmp_path: Path) -> None:
    library = Library(isolated_home)
    library.import_history(write_history(tmp_path / "history.json"))
    summary = library.stats(year=2024)
    assert summary.listening_time_ms == 990_000
    assert summary.qualified_plays == 5
    assert summary.short_plays == 1
    assert summary.unique_tracks == 3
    assert summary.unique_artists == 2
    assert summary.unique_albums == 2
    assert summary.longest_streak_days == 4
    assert summary.most_active_day == date(2024, 1, 3)
    assert summary.most_active_day_ms == 240_000
    assert summary.most_active_month == "2024-01"
    assert summary.most_active_month_ms == 810_000
    assert summary.podcast_listening_ms == 600_000
    artists = library.top_artists(year=2024)
    assert artists[0].artist_name == "Artist One"
    assert artists[0].listening_time_ms == 750_000
    assert artists[1].listening_time_ms == 240_000
    again = library.import_history(tmp_path / "history.json")
    assert again.records_inserted == 0
    assert library.stats(year=2024).listening_time_ms == 990_000


def test_repeated_plays_are_kept_and_copies_are_not_summed(isolated_home: Path, tmp_path: Path) -> None:
    record = {
        "ts": "2024-06-01T12:00:00Z",
        "ms_played": 60_000,
        "master_metadata_track_name": "Again",
        "master_metadata_album_artist_name": "One",
        "spotify_track_uri": "spotify:track:again",
    }
    library = Unwrapped(isolated_home)
    first = tmp_path / "two.json"
    write_history(first, [record, record])
    library.import_history(first)
    third = tmp_path / "three.json"
    write_history(third, [record, record, record])
    added = library.import_history(third)
    assert added.records_inserted == 1
    assert library.stats().qualified_plays == 3


def test_new_york_date_line(isolated_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UNWRAPPED_TIMEZONE", "America/New_York")
    record = {
        "ts": "2024-01-01T00:30:00Z",
        "ms_played": 60_000,
        "master_metadata_track_name": "Late",
        "master_metadata_album_artist_name": "Night",
        "spotify_track_uri": "spotify:track:late",
    }
    library = Unwrapped(isolated_home)
    library.import_history(write_history(tmp_path / "ny.json", [record]))
    assert library.stats(year=2023).listening_time_ms == 60_000
    assert library.stats(year=2024).listening_time_ms is None


def test_london_dst_hours(isolated_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UNWRAPPED_TIMEZONE", "Europe/London")
    records = [
        {
            "ts": "2026-03-29T00:30:00Z",
            "ms_played": 60_000,
            "master_metadata_track_name": "GMT",
            "master_metadata_album_artist_name": "Clock",
            "spotify_track_uri": "spotify:track:gmt",
        },
        {
            "ts": "2026-03-29T01:30:00Z",
            "ms_played": 60_000,
            "master_metadata_track_name": "BST",
            "master_metadata_album_artist_name": "Clock",
            "spotify_track_uri": "spotify:track:bst",
        },
    ]
    library = Unwrapped(isolated_home)
    library.import_history(write_history(tmp_path / "dst.json", records))
    hours = {bucket.key: bucket.listening_time_ms for bucket in library.temporal(year=2026).hours}
    assert hours["00"] == 60_000
    assert hours["02"] == 60_000
    assert hours["01"] == 0


def test_ip_address_is_not_stored(isolated_home: Path, tmp_path: Path) -> None:
    library = Unwrapped(isolated_home)
    library.import_history(write_history(tmp_path / "history.json"))
    blob = library.database.path.read_bytes()
    assert b"203.0.113.9" not in blob
    assert b"not-stored" not in blob


def test_empty_directory_explains_itself(isolated_home: Path, tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "readme.txt").write_text("no", encoding="utf-8")
    with pytest.raises(HistoryImportError, match="JSON"):
        Unwrapped(isolated_home).import_history(empty)


def test_formula_is_neutralised_and_html_is_escaped(isolated_home: Path, tmp_path: Path) -> None:
    record = {
        "ts": "2024-07-01T12:00:00Z",
        "ms_played": 60_000,
        "master_metadata_track_name": '=HYPERLINK("http://evil")',
        "master_metadata_album_artist_name": "<script>alert(1)</script>",
        "spotify_track_uri": "spotify:track:evil",
    }
    library = Unwrapped(isolated_home)
    library.import_history(write_history(tmp_path / "odd.json", [record]))
    csv_path = tmp_path / "history.csv"
    library.export("history", format="csv", output=csv_path)
    text = csv_path.read_text(encoding="utf-8")
    assert "'=HYPERLINK" in text
    report = library.generate_report(output=tmp_path / "report.html", year=2024)
    html = report.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script src=" not in html.lower()
    assert 'href="http' not in html.split("<script", 1)[0]
    assert "default-src 'none'" in html
    library.export("summary", format="json", output=tmp_path / "summary.json")
    payload = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert payload[0]["listening_time_ms"] == 60_000
    parquet = tmp_path / "history.parquet"
    library.export("tracks", format="parquet", output=parquet, year=2024)
    assert parquet.stat().st_size > 0


def test_cli_stats_json(isolated_home: Path, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from unwrapped.cli.app import app

    write_history(tmp_path / "history.json")
    runner = CliRunner()
    imported = runner.invoke(app, ["import", str(tmp_path / "history.json")])
    assert imported.exit_code == 0, imported.output
    result = runner.invoke(app, ["stats", "--year", "2024", "--json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["listening_time_ms"] == 990_000
    assert "Listening time sums" not in result.stdout or "notes" in payload


def test_yoy_ratio_is_null_when_previous_year_is_empty(isolated_home: Path, tmp_path: Path) -> None:
    library = Unwrapped(isolated_home)
    library.import_history(write_history(tmp_path / "history.json"))
    comparison = library.stats(year=2024).year_comparison
    assert comparison is not None
    assert comparison.previous_listening_ms is None
    assert comparison.change_ratio is None
    assert library.stats().year_comparison is None
