# Engineering notes for agents

Unwrapped is a local-first listening-history toolkit. Read `PLAN.md` before changing behaviour. The public docs in `docs/` describe the contracts users rely on.

## Rules that are easy to break

- Listening time comes only from imported `ms_played`. Never copy a track's duration into `ms_played`. Never turn a missing duration into `0`.
- API recently-played rows are observations. They do not add listening time. Overlaps with history stay `overlapping_api` and stay out of totals.
- Spotify top lists are rankings. Do not treat rank as a play count.
- Do not call removed Spotify endpoints (audio features, audio analysis, recommendations, popularity) or undocumented ones.
- Do not invent genres. Report them only when the payload says `genres_available`.
- Do not store tokens, client secrets, IP addresses, usernames, or user agents. Tokens stay in the keyring or `credentials.json`. They are never printed.
- Logout deletes API-derived rows and the metadata cache. It keeps imported history. `data reset --yes` deletes the database. Non-interactive reset requires `--yes`.
- Metadata cache TTL is 7 days. That matches Spotify's rule against keeping a content catalogue.
- Library methods and analytics functions must not print. Plotly is imported only while generating a report.
- `--json` stdout is JSON only. Logs and progress go to stderr.
- CSV formula prefixing applies to CSV text cells only. Do not alter JSON or Parquet values.
- User-controlled names in HTML go through Jinja autoescape. Do not mark them safe.
- Reports must not load a CDN, a remote font, or an analytics script. Plotly is inlined.
- Tests use synthetic data and a fake HTTP transport. Do not add a test that needs live Spotify credentials or the developer keyring.
- Do not commit real listening exports, `unwrapped.duckdb`, tokens, or a filled-in client secret.
- Do not push, publish to PyPI, or rewrite git history unless the user asks.

## Layout

- `src/unwrapped/cli/` presentation only.
- `src/unwrapped/analytics/` DuckDB SQL and typed results. No Rich.
- `src/unwrapped/providers/spotify/` HTTP, OAuth, and history parsing.
- `src/unwrapped/storage/` schema, migrations, writes.
- `src/unwrapped/services/` import, sync, doctor.
- `src/unwrapped/exporters/` and `reporting/` consume analytics models.
- `src/unwrapped/library.py` is the public Python API. Keep it small.

## Checks

```bash
uv sync --all-groups
uv run ruff format --check
uv run ruff check
uv run mypy
uv run pytest
uv build
```

Ruff line length is 120. Mypy is strict. Pytest `pythonpath` is `.` so `tests.support` imports.

The wheel config is `[tool.hatch.build.targets.wheel] packages = ["src/unwrapped"]`. Do not switch it to `only-include` / `force-include`. That layout previously shipped a wheel without the Python package.

## Commits

Conventional Commits. One coherent change per commit. Run the relevant checks first. Do not commit `.venv`, `dist/`, or DuckDB files.

## Product facts encoded in tests

The tiny fixture (`tests/support.py`) for 2024:

- Music listening time `990000` ms. Podcast `600000` ms is excluded from music.
- Qualified plays `5`, short plays `1`.
- Unique tracks `3`, artists `2`, albums `2`.
- Longest streak 1–4 January, 4 days.
- Most active day `2024-01-03` at `240000` ms, not 1 January.
- January total `810000` ms. Artist One `750000`, Artist Two `240000`.

`2024-01-01T00:30Z` is still 2023 in `America/New_York`. Tests set `UNWRAPPED_TIMEZONE=UTC`; a test that needs another zone must set the env var, because the env var beats `config.toml`.
