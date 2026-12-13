"""The ``unwrapped`` command."""

from __future__ import annotations

import logging
import os
import re
import signal
import sys
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, TypedDict

import typer

from unwrapped import __version__
from unwrapped.cli.render import (
    View,
    render_albums,
    render_artists,
    render_doctor,
    render_export,
    render_genres,
    render_history,
    render_import,
    render_overview,
    render_sync,
    render_tracks,
)
from unwrapped.config import load_settings, system_timezone, write_settings
from unwrapped.constants import TOP_TIME_RANGES
from unwrapped.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConfigError,
    HistoryImportError,
    PeriodError,
    RateLimitError,
    UnwrappedError,
    UsageError,
)
from unwrapped.library import Unwrapped
from unwrapped.periods import resolve_period
from unwrapped.providers.spotify.auth import login
from unwrapped.services.doctor import run_doctor
from unwrapped.services.importer import import_history as import_history_files
from unwrapped.services.sync import run_watch
from unwrapped.storage.repository import Repository

app = typer.Typer(
    name="unwrapped",
    help="Local-first music listening analytics.",
    no_args_is_help=False,
    invoke_without_command=True,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
)
auth_app = typer.Typer(help="Connect or disconnect Spotify.", no_args_is_help=True)
config_app = typer.Typer(help="Show or change non-secret settings.", no_args_is_help=True)
spotify_app = typer.Typer(
    help="Rankings and playlists stored from the last Spotify sync. These are not play counts.",
    no_args_is_help=True,
)
data_app = typer.Typer(help="Delete local data.", no_args_is_help=True)
app.add_typer(auth_app, name="auth")
app.add_typer(config_app, name="config")
app.add_typer(spotify_app, name="spotify")
app.add_typer(data_app, name="data")

Year = Annotated[int | None, typer.Option("--year", help="Calendar year in your time zone.")]
Month = Annotated[str | None, typer.Option("--month", help="Month as YYYY-MM.")]
FromDate = Annotated[str | None, typer.Option("--from", help="Inclusive start date, YYYY-MM-DD.")]
ToDate = Annotated[str | None, typer.Option("--to", help="Inclusive end date, YYYY-MM-DD.")]
Last = Annotated[str | None, typer.Option("--last", help="Recent window, such as 90d, 12w, 6m, or 1y.")]
AllTime = Annotated[bool, typer.Option("--all-time", help="Use all stored history.")]
AsJson = Annotated[bool, typer.Option("--json", help="Print JSON to stdout and nothing else.")]
Top = Annotated[int, typer.Option("--top", min=1, max=500, help="How many rows to show.")]
By = Annotated[str, typer.Option("--by", help="Rank by time or plays.")]


@dataclass
class State:
    view: View
    home: Path | None
    verbose: bool


@app.callback()
def root(
    ctx: typer.Context,
    version: Annotated[bool, typer.Option("--version", help="Print the version and exit.")] = False,
    verbose: Annotated[bool, typer.Option("--verbose", help="Write more detail to the log.")] = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Print a single summary line.")] = False,
    no_color: Annotated[bool, typer.Option("--no-color", help="Disable colour.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON to stdout.")] = False,
    home: Annotated[Path | None, typer.Option("--home", help="Use this directory instead of the default.")] = None,
) -> None:
    """Your listening history, on your terms."""

    if version:
        typer.echo(__version__)
        raise typer.Exit()
    ctx.obj = State(
        view=View(quiet=quiet, as_json=as_json, no_color=no_color),
        home=home,
        verbose=verbose,
    )
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit(1)


@app.command()
def init(ctx: typer.Context) -> None:
    """Create the local home directory, config file, and database."""

    state = _state(ctx)
    settings = load_settings(state.home)
    created = not settings.config_path.exists()
    if created and not os.environ.get("UNWRAPPED_TIMEZONE"):
        settings = load_settings(settings.home, timezone=system_timezone())
        write_settings(settings)
    elif created:
        write_settings(settings)
    settings.paths.ensure()
    version = Unwrapped(settings.home).database.schema_version()
    state.view.line(
        f"{'Created' if created else 'Ready'} {settings.home} (schema {version}). "
        "Import extended streaming history with `unwrapped import`, or run `unwrapped demo`."
    )


@app.command()
def doctor(ctx: typer.Context) -> None:
    """Check the local setup. Warnings do not mean history import is blocked."""

    state = _state(ctx)
    uw = _library(state)
    _configure_logging(uw, state.verbose)
    checks = run_doctor(uw.settings, uw.database, uw.credentials)
    render_doctor(state.view, checks)
    if any(check.status == "fail" for check in checks):
        raise typer.Exit(1)


@config_app.command("show")
def config_show(ctx: typer.Context) -> None:
    """Print the effective configuration. Tokens are not included."""

    state = _state(ctx)
    settings = _library(state).settings
    payload = {
        "timezone": settings.timezone,
        "spotify_client_id": settings.spotify_client_id,
        "spotify_redirect_uri": settings.spotify_redirect_uri,
        "sync_interval_minutes": settings.sync_interval_minutes,
        "export_format": settings.export_format,
        "report_theme": settings.report_theme,
        "home": str(settings.home),
        "config_path": str(settings.config_path),
    }
    state.view.show(payload, lambda: state.view.out.print(_render_toml(settings)))


@config_app.command("path")
def config_path(ctx: typer.Context) -> None:
    """Print the configuration file path."""

    state = _state(ctx)
    settings = _library(state).settings
    state.view.show({"path": str(settings.config_path)}, lambda: state.view.line(str(settings.config_path)))


@config_app.command("set")
def config_set(ctx: typer.Context, key: str, value: str) -> None:
    """Set one option. Example: unwrapped config set timezone Europe/London."""

    state = _state(ctx)
    settings = _library(state).settings
    mapping = {
        "timezone": "timezone",
        "general.timezone": "timezone",
        "spotify.client_id": "spotify_client_id",
        "spotify.redirect_uri": "spotify_redirect_uri",
        "sync.interval_minutes": "sync_interval_minutes",
        "export.default_format": "export_format",
        "report.theme": "report_theme",
    }
    field = mapping.get(key)
    if field is None:
        raise UsageError(
            "Unknown setting. Use timezone, spotify.client_id, spotify.redirect_uri, "
            "sync.interval_minutes, export.default_format, or report.theme."
        )
    current = settings.model_dump()
    if field == "sync_interval_minutes":
        try:
            current[field] = int(value)
        except ValueError as exc:
            raise UsageError("sync.interval_minutes must be a whole number of minutes.") from exc
    else:
        current[field] = value
    updated = load_settings(
        settings.home,
        timezone=str(current["timezone"]),
        spotify_client_id=str(current["spotify_client_id"]),
        spotify_redirect_uri=str(current["spotify_redirect_uri"]),
        sync_interval_minutes=int(current["sync_interval_minutes"]),
        export_format=str(current["export_format"]),
        report_theme=str(current["report_theme"]),
    )
    write_settings(updated)
    state.view.line(f"Updated {key} in {updated.config_path}.")


@auth_app.command("login")
def auth_login(
    ctx: typer.Context,
    no_browser: Annotated[bool, typer.Option("--no-browser", help="Print the URL and ask for the redirect.")] = False,
) -> None:
    """Sign in with Spotify in a browser. No client secret is used."""

    state = _state(ctx)
    uw = _library(state)
    _configure_logging(uw, state.verbose)
    login(uw.settings, uw.credentials, open_browser=not no_browser)
    try:
        from unwrapped.providers.spotify.client import SpotifyClient

        client = SpotifyClient(client_id=uw.settings.spotify_client_id, store=uw.credentials)
        try:
            profile = client.profile()
        finally:
            client.close()
        name = profile.display_name or profile.id
        state.view.line(f"Logged in as {name}.")
    except UnwrappedError as exc:
        state.view.line(f"Logged in. The profile could not be read yet: {exc}")


@auth_app.command("status")
def auth_status(ctx: typer.Context) -> None:
    """Show whether Spotify credentials are stored. Tokens are not printed."""

    state = _state(ctx)
    uw = _library(state)
    token = uw.credentials.load()
    payload = {
        "logged_in": token is not None,
        "client_id_set": bool(uw.settings.spotify_client_id),
        "redirect_uri": uw.settings.spotify_redirect_uri,
        "storage": "file" if uw.credentials.using_file else "keyring",
        "expires_at": token.expires_at.isoformat() if token else None,
        "scope": token.scope if token else "",
    }

    def human() -> None:
        if token is None:
            state.view.line("Not logged in. History import works without Spotify.")
            return
        where = "a local file" if uw.credentials.using_file else "the system keyring"
        state.view.line(f"Logged in. Tokens are in {where}. Access expires at {token.expires_at.isoformat()}.")

    state.view.show(payload, human)


@auth_app.command("logout")
def auth_logout(ctx: typer.Context) -> None:
    """Remove Spotify tokens and API-derived rows. Imported history is kept."""

    state = _state(ctx)
    uw = _library(state)
    uw.credentials.clear()
    with uw.database.session() as conn:
        Repository(conn).forget_api_data()
    state.view.line("Removed Spotify tokens and API-derived rows. Imported history was kept.")


@app.command("import")
def import_cmd(
    ctx: typer.Context,
    path: Annotated[Path, typer.Argument(help="A JSON file, a directory, or a Spotify export zip.")],
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Parse and count without writing.")] = False,
) -> None:
    """Import Spotify extended or account streaming history."""

    state = _state(ctx)
    uw = _library(state)

    def progress(label: str) -> None:
        state.view.note(label)

    result = import_history_files(uw.database, path, dry_run=dry_run, progress=progress)
    render_import(state.view, result)


@app.command()
def demo(ctx: typer.Context) -> None:
    """Import a fictional listening history so you can try Unwrapped offline."""

    state = _state(ctx)
    uw = _library(state)
    render_import(state.view, uw.load_demo())


@app.command()
def sync(
    ctx: typer.Context,
    watch: Annotated[bool, typer.Option("--watch", help="Keep syncing in the foreground.")] = False,
    interval: Annotated[str | None, typer.Option("--interval", help="Watch interval, such as 15m.")] = None,
    enrich: Annotated[bool, typer.Option("--enrich/--no-enrich", help="Cache track metadata after sync.")] = True,
) -> None:
    """Fetch recently played tracks and Spotify's own top-item rankings."""

    state = _state(ctx)
    uw = _library(state)
    _configure_logging(uw, state.verbose)
    if not watch:
        render_sync(state.view, uw.sync(enrich=enrich))
        return
    seconds = _interval(interval, uw.settings.sync_interval_minutes)
    stop = {"flag": False}

    def handle(signum: int, frame: object) -> None:
        stop["flag"] = True
        _ = signum, frame

    signal.signal(signal.SIGINT, handle)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle)
    state.view.note(f"Watching every {seconds // 60} minutes. Press Ctrl+C to stop.")
    last = run_watch(
        uw.database,
        uw.settings,
        uw.credentials,
        interval_seconds=seconds,
        sleep=time.sleep,
        should_stop=lambda: bool(stop["flag"]),
        on_message=state.view.note,
    )
    when = "no successful sync yet" if last is None else last.isoformat()
    state.view.line(f"Stopped. Last successful sync: {when}.")


@spotify_app.command("artists")
def spotify_artists(
    ctx: typer.Context,
    time_range: Annotated[str, typer.Option("--range", help="short_term, medium_term, or long_term.")] = "short_term",
) -> None:
    """Show the latest Spotify top-artist snapshot. This is a ranking, not a play count."""

    _spotify_top(ctx, "artists", time_range)


@spotify_app.command("tracks")
def spotify_tracks(
    ctx: typer.Context,
    time_range: Annotated[str, typer.Option("--range", help="short_term, medium_term, or long_term.")] = "short_term",
) -> None:
    """Show the latest Spotify top-track snapshot. This is a ranking, not a play count."""

    _spotify_top(ctx, "tracks", time_range)


@spotify_app.command("playlists")
def spotify_playlists(ctx: typer.Context) -> None:
    """Show playlists stored from the last sync."""

    state = _state(ctx)
    uw = _library(state)
    with uw.database.session() as conn:
        rows = Repository(conn).latest_playlists()
    payload = [{"name": name, "owner": owner, "items": count} for name, owner, count in rows]

    def human() -> None:
        if not rows:
            state.view.line("No playlists stored. Run unwrapped sync after unwrapped auth login.")
            return
        for name, owner, count in rows:
            items = "unknown" if count is None else str(count)
            state.view.line(f"{name}  ·  {owner or 'unknown owner'}  ·  {items} items")

    state.view.show(payload, human)


@app.command()
def stats(
    ctx: typer.Context,
    year: Year = None,
    month: Month = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    last: Last = None,
    all_time: AllTime = False,
    as_json: AsJson = False,
) -> None:
    """Summarise measured listening time and coverage for a period."""

    state = _state(ctx, as_json)
    uw = _library(state)
    render_overview(state.view, uw.stats(**_period(year, month, from_date, to_date, last, all_time)))


@app.command()
def artists(
    ctx: typer.Context,
    top: Top = 20,
    by: By = "time",
    year: Year = None,
    month: Month = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    last: Last = None,
    all_time: AllTime = False,
    as_json: AsJson = False,
) -> None:
    """Artists ranked from imported history."""

    state = _state(ctx, as_json)
    uw = _library(state)
    period = _period(year, month, from_date, to_date, last, all_time)
    render_artists(state.view, uw.top_artists(limit=top, by=_by(by), **period))


@app.command()
def tracks(
    ctx: typer.Context,
    top: Top = 50,
    by: By = "time",
    year: Year = None,
    month: Month = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    last: Last = None,
    all_time: AllTime = False,
    as_json: AsJson = False,
) -> None:
    """Tracks ranked from imported history."""

    state = _state(ctx, as_json)
    uw = _library(state)
    period = _period(year, month, from_date, to_date, last, all_time)
    render_tracks(state.view, uw.top_tracks(limit=top, by=_by(by), **period))


@app.command()
def albums(
    ctx: typer.Context,
    top: Top = 20,
    by: By = "time",
    year: Year = None,
    month: Month = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    last: Last = None,
    all_time: AllTime = False,
    as_json: AsJson = False,
) -> None:
    """Albums ranked from imported history."""

    state = _state(ctx, as_json)
    uw = _library(state)
    period = _period(year, month, from_date, to_date, last, all_time)
    render_albums(state.view, uw.top_albums(limit=top, by=_by(by), **period))


@app.command()
def genres(
    ctx: typer.Context,
    top: Top = 10,
    year: Year = None,
    month: Month = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    last: Last = None,
    all_time: AllTime = False,
    as_json: AsJson = False,
) -> None:
    """Genres, only when Spotify has actually returned them."""

    state = _state(ctx, as_json)
    uw = _library(state)
    render_genres(state.view, uw.genre_report(limit=top, **_period(year, month, from_date, to_date, last, all_time)))


@app.command()
def history(
    ctx: typer.Context,
    limit: Annotated[int, typer.Option("--limit", min=1, max=1000)] = 100,
    year: Year = None,
    month: Month = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    last: Last = None,
    all_time: AllTime = False,
    as_json: AsJson = False,
) -> None:
    """Show recent listening records, newest first."""

    state = _state(ctx, as_json)
    uw = _library(state)
    render_history(
        state.view,
        uw.listening_history(limit=limit, **_period(year, month, from_date, to_date, last, all_time)),
    )


@app.command("export")
def export_cmd(
    ctx: typer.Context,
    dataset: Annotated[
        str,
        typer.Argument(help="history, artists, tracks, albums, summary, daily, monthly, hourly, or all."),
    ],
    fmt: Annotated[str | None, typer.Option("--format", help="csv, json, or parquet.")] = None,
    output: Annotated[Path | None, typer.Option("--output", help="File or directory to write.")] = None,
    top: Annotated[int | None, typer.Option("--top", help="Limit for artist, track, and album exports.")] = None,
    by: By = "time",
    year: Year = None,
    month: Month = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    last: Last = None,
    all_time: AllTime = False,
) -> None:
    """Export listening data. CSV and JSON can go to stdout; Parquet needs a file."""

    state = _state(ctx)
    uw = _library(state)
    result = uw.export(
        dataset,
        format=fmt or uw.settings.export_format,
        output=output,
        top=top,
        by=_by(by),
        **_period(year, month, from_date, to_date, last, all_time),
    )
    render_export(state.view, result)


@app.command()
def report(
    ctx: typer.Context,
    output: Annotated[Path | None, typer.Option("--output", help="HTML file to write.")] = None,
    open_report: Annotated[bool, typer.Option("--open", help="Open the report in a browser.")] = False,
    theme: Annotated[str | None, typer.Option("--theme", help="auto, light, or dark.")] = None,
    year: Year = None,
    month: Month = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    last: Last = None,
    all_time: AllTime = False,
) -> None:
    """Write a self-contained HTML report. It does not load anything from the network."""

    state = _state(ctx)
    uw = _library(state)
    period = resolve_period(uw.settings.timezone, **_period(year, month, from_date, to_date, last, all_time))
    destination = output or (uw.settings.paths.reports / f"unwrapped-{_slug(period.label)}.html")
    path = uw.generate_report(
        output=destination,
        theme=theme,
        **_period(year, month, from_date, to_date, last, all_time),
    )
    state.view.line(str(path))
    if open_report:
        webbrowser.open(path.resolve().as_uri())


@data_app.command("reset")
def data_reset(
    ctx: typer.Context,
    yes: Annotated[bool, typer.Option("--yes", help="Delete without a prompt.")] = False,
) -> None:
    """Delete the local database. Config and Spotify tokens are kept."""

    state = _state(ctx)
    uw = _library(state)
    _confirm(yes, "Delete the local listening database?")
    database = uw.settings.paths.database
    for candidate in (database, Path(str(database) + ".wal")):
        if candidate.exists():
            candidate.unlink()
    state.view.line(f"Deleted {database}. Imported history is gone. Config and tokens were kept.")


@data_app.command("forget-api")
def data_forget_api(ctx: typer.Context) -> None:
    """Delete API-derived rows and the metadata cache. Imported history is kept."""

    state = _state(ctx)
    uw = _library(state)
    with uw.database.session() as conn:
        Repository(conn).forget_api_data()
    state.view.line("Deleted API-derived rows and cached metadata. Imported history was kept.")


def main() -> None:
    """Entry point used by the installed script."""

    try:
        code = app(prog_name="unwrapped", standalone_mode=False)
    except UnwrappedError as exc:
        ConsoleError().print(str(exc))
        code = _exit_code(exc)
    except KeyboardInterrupt:
        code = 130
    raise SystemExit(0 if code is None else code)


def _state(ctx: typer.Context, as_json: bool = False) -> State:
    state = ctx.find_root().obj
    if not isinstance(state, State):
        raise UsageError("Internal error: the command context was not initialised.")
    if as_json:
        state.view.as_json = True
    return state


def _library(state: State) -> Unwrapped:
    return Unwrapped(state.home)


class _PeriodOptions(TypedDict):
    year: int | None
    month: str | None
    from_date: str | None
    to_date: str | None
    last: str | None
    all_time: bool


def _period(
    year: int | None,
    month: str | None,
    from_date: str | None,
    to_date: str | None,
    last: str | None,
    all_time: bool,
) -> _PeriodOptions:
    return {
        "year": year,
        "month": month,
        "from_date": from_date,
        "to_date": to_date,
        "last": last,
        "all_time": all_time,
    }


def _by(value: str) -> str:
    if value not in {"time", "plays"}:
        raise UsageError("--by must be time or plays.")
    return value


def _interval(value: str | None, fallback_minutes: int) -> int:
    raw = value if value is not None else f"{fallback_minutes}m"
    match = re.fullmatch(r"(\d+)([smh])", raw.strip())
    if match:
        number = int(match.group(1))
        seconds = number * {"s": 1, "m": 60, "h": 3600}[match.group(2)]
    elif raw.isdigit():
        seconds = int(raw) * 60
    else:
        raise UsageError("Interval must look like 15m, 1h, or 90s.")
    if seconds < 60:
        raise UsageError("The sync interval must be at least 60 seconds so Spotify is not polled too often.")
    return seconds


def _spotify_top(ctx: typer.Context, kind: str, time_range: str) -> None:
    if time_range not in TOP_TIME_RANGES:
        raise UsageError("--range must be short_term, medium_term, or long_term.")
    state = _state(ctx)
    uw = _library(state)
    with uw.database.session() as conn:
        rows = Repository(conn).latest_top_items(kind, time_range)
    payload = [{"rank": rank, "name": name, "secondary": secondary} for rank, name, secondary in rows]

    def human() -> None:
        if not rows:
            state.view.line(
                "No Spotify snapshot stored for that range. These rankings are not play counts. "
                "Run unwrapped auth login and unwrapped sync."
            )
            return
        state.view.note(f"Spotify {time_range} ranking. This is not a play count.")
        for rank, name, secondary in rows:
            extra = f" · {secondary}" if secondary else ""
            state.view.line(f"{rank:2}  {name}{extra}")

    state.view.show(payload, human)


def _confirm(yes: bool, message: str) -> None:
    if yes:
        return
    if not sys.stdin.isatty():
        raise UsageError(f"{message} Re-run with --yes to confirm.")
    typer.confirm(message, abort=True)


def _slug(label: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", label).strip("-").lower()
    return cleaned or "report"


def _render_toml(settings: object) -> str:
    from unwrapped.config import Settings, render_config

    if isinstance(settings, Settings):
        return render_config(settings)
    return ""


def _configure_logging(uw: Unwrapped, verbose: bool) -> None:
    uw.settings.paths.logs.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("unwrapped")
    logger.handlers.clear()
    logger.setLevel(logging.INFO if verbose else logging.WARNING)
    handler = logging.FileHandler(uw.settings.paths.log_file, encoding="utf-8")
    handler.addFilter(_Redact())
    logger.addHandler(handler)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


class _Redact(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = re.sub(
                r"(access_token|refresh_token|code)=[^&\s]+",
                r"\1=redacted",
                record.msg,
            )
        return True


class ConsoleError:
    def print(self, message: str) -> None:
        from rich.console import Console

        Console(file=sys.stderr, highlight=False).print(f"[bold]error:[/bold] {message}")


def _exit_code(exc: UnwrappedError) -> int:
    if isinstance(exc, (AuthenticationError, AuthorizationError, RateLimitError)):
        return 3
    if isinstance(exc, (ConfigError, PeriodError, UsageError, HistoryImportError)):
        return 1
    return 2
