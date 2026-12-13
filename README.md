# Unwrapped

Your Spotify listening history, on your terms.

Unwrapped is an open-source, local-first toolkit for exploring, analysing and exporting your Spotify listening data. It's like Spotify Wrapped, but available whenever you want, with data you actually own.

Import the extended streaming history Spotify gives you, or optionally connect the Web API for the short window of recent plays it still exposes. Everything stays in a DuckDB file on your machine. There is no Unwrapped account and no telemetry.

Unwrapped is an independent project. It is not affiliated with, endorsed by, or supported by Spotify.

## Features

- Import extended streaming history and the older account streaming history from JSON files, directories, or a zip export.
- Keep a local database that does not double-count when you import the same export again, and does keep genuine repeated plays.
- Explore listening time, artists, tracks, albums, streaks, sessions, and calendars from the terminal.
- Export CSV, JSON, and Parquet with stable columns and a metadata sidecar.
- Generate a self-contained HTML report that works offline. No CDN, no remote fonts, no analytics scripts.
- Optional Spotify login with OAuth 2.0 Authorization Code and PKCE. No client secret is shipped or required.
- The same operations are available as a Python library.

Listening time comes only from imported history, where Spotify recorded `ms_played`. The Web API does not provide a complete history or a duration for recently played tracks. Unwrapped leaves those durations unknown. It does not fill them in with the length of the song.

## Install

Unwrapped requires Python 3.12 or newer.

```bash
uv tool install unwrapped
```

or:

```bash
pipx install unwrapped
```

From a checkout:

```bash
uv sync
uv run unwrapped --help
```

The `unwrapped` name was unused on PyPI’s simple index when this release was prepared (13 December 2026). Check again before publishing. This repository does not publish packages on its own.

## Try it without Spotify

```bash
unwrapped init
unwrapped demo
unwrapped stats
unwrapped artists --top 10
unwrapped report --output ./example-report.html --open
```

`unwrapped demo` imports a sample history built from real songs (The Police, Fleetwood Mac, Kings of Leon, and others). Every play and timestamp is made up. Importing it again does not inflate the totals.

The same catalogue is checked in as [examples/streaming_history.json](examples/streaming_history.json). A report generated from it, in UTC, is [examples/report.html](examples/report.html). Open that file in a browser. It does not load anything from the network. A short library script is [examples/explore.py](examples/explore.py).

## Import your Spotify history

This is the useful path, and it does not need a Spotify developer application.

1. In the Spotify account privacy page, request your extended streaming history. Spotify says this can take up to 30 days. The older “account data” download only covers about the past year and is less precise.
2. Download the zip.
3. Import it:

```bash
unwrapped import ~/Downloads/my_spotify_data.zip
```

You can also pass a directory or one JSON file. The same file is skipped on the next import. Overlapping exports keep the largest number of identical plays seen in one file, so repeated listens stay and duplicated downloads do not add together.

IP addresses, usernames, and user-agent strings in the export are dropped and are not written to the database. Field details and the zip limits are in [docs/spotify-history.md](docs/spotify-history.md).

## Spotify Web API

The API is optional. It can fetch:

- your profile id and display name
- about the last 50 recently played tracks, without how long they played
- Spotify’s own top artists and tracks for its short, medium, and long ranges (rankings, not play counts)
- playlist names
- temporary track and artist metadata, cached for 7 days

It cannot fetch your full history. Audio features, audio analysis, recommendations, and popularity scores are not available to new applications and Unwrapped does not call them. Artist genres are reported only when Spotify actually includes a `genres` field. Personal-tier apps often do not receive one.

Spotify’s Personal tier (the current name for what used to be development mode) allows one client ID and a handful of allowlisted Premium users. Unwrapped does not ship a shared client ID.

### Create an application

1. Open the [Spotify developer dashboard](https://developer.spotify.com/dashboard) and create an app.
2. Leave it a public client. Do not copy a client secret into Unwrapped. There is nowhere to put one.
3. Add this redirect URI exactly:

   `http://127.0.0.1:8765/callback`

4. Copy the client ID (32 letters and digits).

```bash
unwrapped config set spotify.client_id YOUR_CLIENT_ID
unwrapped auth login
unwrapped sync
```

`unwrapped auth login` opens a browser, checks the OAuth `state`, and stores tokens in the operating-system keyring. If the keyring is unavailable, set `UNWRAPPED_DISABLE_KEYRING=1` and Unwrapped stores them in a permission-restricted `credentials.json` under the Unwrapped home. Tokens are never printed and never stored in the DuckDB file or in `config.toml`. The full setup is in [docs/authentication.md](docs/authentication.md).

`unwrapped auth logout` deletes the tokens and the rows that came from the API. Imported extended history is kept until you delete it. Spotify’s developer terms require Spotify personal data obtained through the API to be removed after you disconnect; logout and `unwrapped data forget-api` do that locally. Extended history is a copy you requested under your privacy rights, not a cache of the Web API, and it stays until you run `unwrapped data reset --yes`.

Recently played rows that fall within 15 minutes of an imported row for the same track are marked as overlaps and left out of the totals, so one play is not counted twice. If they cannot be matched safely, both rows are kept and the API row still contributes no listening time.

## Commands

```bash
unwrapped init
unwrapped doctor
unwrapped config show

unwrapped import ./spotify-data.zip
unwrapped demo

unwrapped stats
unwrapped stats --year 2026
unwrapped stats --month 2026-12
unwrapped stats --from 2026-01-01 --to 2026-06-30
unwrapped artists --top 20
unwrapped tracks --top 50 --by plays
unwrapped albums --last 90d
unwrapped history --limit 100
unwrapped genres

unwrapped export history --format csv
unwrapped export artists --format json --top 100
unwrapped export all --format parquet --output ./exports/

unwrapped report --year 2026
unwrapped report --all-time --output ./wrapped.html --open

unwrapped auth login
unwrapped auth status
unwrapped auth logout
unwrapped sync
unwrapped sync --watch --interval 15m
unwrapped spotify artists --range short_term
unwrapped spotify tracks --range medium_term
unwrapped spotify playlists

unwrapped data forget-api
unwrapped data reset --yes
```

Global flags: `--verbose`, `--quiet`, `--no-color`, `--json`, `--home`. `--json` writes only JSON to stdout. Progress and logs go to stderr.

Date filters are inclusive in your time zone and cannot be combined. `--last 90d` includes today. The default is all stored history. Timestamps are stored in UTC. Calendar stats use the time zone in the config.

Exit codes: `0` success, `1` configuration or usage, `2` a runtime failure, `3` Spotify authentication or permission errors. Typer’s own flag parser uses `2` when a flag is malformed.

## Python

```python
from unwrapped import Unwrapped

uw = Unwrapped()
uw.import_history("./spotify-data.zip")

summary = uw.stats(year=2026)
artists = uw.top_artists(limit=20, year=2026)
tracks = uw.top_tracks(limit=50, year=2026)

uw.export("history", format="csv", output="./history.csv", year=2026)
uw.generate_report(year=2026, output="./report.html")
```

Library methods do not print. See [examples/explore.py](examples/explore.py). Export columns and the metadata sidecar are documented in [docs/exports.md](docs/exports.md). How each statistic is defined is in [docs/methodology.md](docs/methodology.md).

## Where data lives

Unwrapped uses the platform data directory (`~/Library/Application Support/unwrapped` on macOS, `~/.local/share/unwrapped` on Linux, `%LOCALAPPDATA%\unwrapped` on Windows). `UNWRAPPED_HOME` overrides it.

```text
unwrapped/
  config.toml
  unwrapped.duckdb
  credentials.json    # only if the keyring is disabled
  demo/
  exports/
  reports/
  logs/
```

Configuration precedence is: explicit arguments, environment variables, `config.toml`, then defaults.

| Variable | Config key |
|---|---|
| `UNWRAPPED_TIMEZONE` | `general.timezone` |
| `UNWRAPPED_SPOTIFY_CLIENT_ID` | `spotify.client_id` |
| `UNWRAPPED_SPOTIFY_REDIRECT_URI` | `spotify.redirect_uri` |
| `UNWRAPPED_SYNC_INTERVAL_MINUTES` | `sync.interval_minutes` |
| `UNWRAPPED_EXPORT_FORMAT` | `export.default_format` |
| `UNWRAPPED_REPORT_THEME` | `report.theme` |
| `UNWRAPPED_HOME` | application directory |
| `UNWRAPPED_DISABLE_KEYRING` | force the credentials file |

Do not put tokens or a client secret in `config.toml`.

## Privacy

- Listening data is processed on your computer.
- There is no telemetry.
- Exports contain listening records, not tokens.
- CSV cells that begin with `=`, `+`, `-`, `@`, or a tab are prefixed so a spreadsheet does not treat them as formulas.
- HTML reports escape track and artist names.
- Reports are personal. They say so at the top. Do not publish one unless you mean to share that history.
- Metadata fetched from the Web API expires after 7 days and is deleted on logout. Unwrapped does not keep a Spotify catalogue.

More detail is in [docs/privacy.md](docs/privacy.md), [docs/methodology.md](docs/methodology.md), and [docs/automation.md](docs/automation.md). Scheduled sync examples for cron, launchd, systemd, and Task Scheduler are in the automation doc, including why not to put a real export or refresh token on a hosted CI runner.

## Development and licence

```bash
uv sync --all-groups
uv run ruff format --check
uv run ruff check
uv run mypy
uv run pytest
```

Tests use synthetic data and a fake Spotify transport. They do not need Spotify credentials and they do not touch your keyring. See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [CHANGELOG.md](CHANGELOG.md).

MIT. See [LICENSE](LICENSE).
