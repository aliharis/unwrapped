# Changelog

All notable changes to Unwrapped are documented here. The format is based on Keep a Changelog, and the project uses semantic versioning.

## [0.1.0] - 2026-12-13

First public release.

### Added

- `unwrapped` command-line tool for local listening analytics.
- Import of Spotify extended streaming history and older account streaming history from a JSON file, a directory, or a zip export, with deduplication that keeps real repeated plays.
- DuckDB storage under the platform data directory, with versioned SQL migrations.
- Overview, artist, track, album, and calendar statistics, plus sessions, streaks, discovery, and concentration.
- Consistent date filters: `--year`, `--month`, `--from`/`--to`, `--last`, and `--all-time`.
- CSV, JSON, and Parquet exports with schema version 1 and a metadata sidecar.
- Self-contained HTML reports with inlined charts and no remote assets.
- Optional Spotify Web API login using OAuth 2.0 Authorization Code with PKCE, keyring storage, and a permission-restricted file fallback.
- Incremental sync of recently played tracks, top-item snapshots, and playlists, with conservative overlap handling against imported history.
- A public `Unwrapped` Python class.
- A demo history built from real songs with synthetic plays, and a generated example report.
- GitHub Actions for formatting, lint, types, tests on Linux, macOS, and Windows, and a wheel install check.

### Notes

Listening time is measured only from imported history. The Web API does not provide a complete history or playback duration for recently played tracks. Those values stay unknown.

This release is not published to PyPI from the repository itself. The project name `unwrapped` was unused on the PyPI simple index on 13 December 2026. Confirm that again before uploading.
