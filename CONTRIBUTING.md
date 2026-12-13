# Contributing

Unwrapped is a local-first tool. Changes should keep listening data on the user's machine and should not invent statistics.

## Setup

```bash
uv sync --all-groups
uv run unwrapped --help
```

Python 3.12 or newer. Development tools are Ruff, Mypy, and pytest, installed with the `dev` group.

## Before a change is ready

```bash
uv run ruff format
uv run ruff check
uv run mypy
uv run pytest
```

CI runs those commands, then builds a wheel and checks that the package, the HTML template, the report stylesheet, and the SQL migration are inside it. Tests must pass without Spotify credentials. Use the fake HTTP transport in `tests/test_spotify.py` for API behaviour.

Do not commit:

- real listening history
- `unwrapped.duckdb` or its WAL
- access tokens, refresh tokens, or a client secret
- `.venv/`, `dist/`, or caches

The demo catalogue uses real artist and track names, but its plays, timestamps, and track URIs are synthetic. It and `examples/` are meant to be committed.

## What to change where

- Parsing and archive safety live in `providers/spotify/history.py` and `services/archive.py`.
- Dedup and inserts live in `storage/repository.py`.
- Statistics live in `analytics/engine.py` and return models from `analytics/models.py`. Add a metric there first, then surface it in the CLI, export, or report.
- New SQL belongs in a new file under `storage/migrations/`. Do not edit a migration that has already shipped in a release. The 0.1.0 migration is `001_initial.sql`.
- CLI output belongs in `cli/`. Do not print from `library.py` or `analytics/`.

## Design constraints

- Missing durations stay null.
- API rows never become listening time.
- Overlapping API and history rows are not merged into one row. The API row is marked and excluded from totals.
- Exports keep stable column names. A breaking column change needs a new `EXPORT_SCHEMA_VERSION` and a changelog entry.
- HTML stays self-contained. No CDN links.

## Commits and pull requests

Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `ci:`).

A pull request should say what changed, why, and how you checked it. If the change affects a number users see, include the fixture or the formula.

Unwrapped is not affiliated with Spotify. Do not add Spotify branding, unofficial endpoints, or a shared client ID.

## Licence

By contributing you agree that your contribution is licensed under the MIT licence in `LICENSE`.
