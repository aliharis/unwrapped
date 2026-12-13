"""Public Python API.

Construct :class:`Unwrapped` and call its methods. Nothing here prints, opens a
browser, or reads the terminal.
"""

from __future__ import annotations

from pathlib import Path

from unwrapped.analytics.engine import (
    advanced,
    albums,
    artists,
    genres,
    history,
    overview,
    temporal,
    tracks,
)
from unwrapped.analytics.models import (
    Advanced,
    AlbumStat,
    ArtistStat,
    GenreReport,
    HistoryEntry,
    Overview,
    Temporal,
    TrackStat,
)
from unwrapped.config import load_settings
from unwrapped.demo import install_demo
from unwrapped.exporters.export import export_dataset
from unwrapped.periods import ResolvedPeriod, resolve_period
from unwrapped.providers.spotify.credentials import CredentialStore
from unwrapped.services.importer import import_history
from unwrapped.services.results import ExportResult, ImportResult, SyncResult
from unwrapped.services.sync import run_sync
from unwrapped.storage.database import Database


class Unwrapped:
    """A local listening library stored under an Unwrapped home directory."""

    def __init__(self, home: str | Path | None = None) -> None:
        path = Path(home).expanduser() if home is not None else None
        self.settings = load_settings(path)
        self.settings.paths.ensure()
        self.database = Database(self.settings.paths.database)
        self.credentials = CredentialStore(self.settings.paths)

    def import_history(self, path: str | Path, *, dry_run: bool = False) -> ImportResult:
        """Import a Spotify history JSON file, directory, or zip archive."""

        return import_history(self.database, Path(path), dry_run=dry_run)

    def load_demo(self) -> ImportResult:
        """Import the built-in synthetic history. Running it again adds nothing."""

        return install_demo(self.database, self.settings.paths.home)

    def stats(
        self,
        *,
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> Overview:
        """Overview for one period. The default period is all time."""

        with self.database.session() as conn:
            return overview(conn, self._period(year, month, from_date, to_date, last, all_time))

    def top_artists(
        self,
        *,
        limit: int = 20,
        by: str = "time",
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> list[ArtistStat]:
        with self.database.session() as conn:
            return artists(
                conn,
                self._period(year, month, from_date, to_date, last, all_time),
                limit=limit,
                by=by,
            )

    def top_tracks(
        self,
        *,
        limit: int = 50,
        by: str = "time",
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> list[TrackStat]:
        with self.database.session() as conn:
            return tracks(
                conn,
                self._period(year, month, from_date, to_date, last, all_time),
                limit=limit,
                by=by,
            )

    def top_albums(
        self,
        *,
        limit: int = 20,
        by: str = "time",
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> list[AlbumStat]:
        with self.database.session() as conn:
            return albums(
                conn,
                self._period(year, month, from_date, to_date, last, all_time),
                limit=limit,
                by=by,
            )

    def listening_history(
        self,
        *,
        limit: int = 100,
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> list[HistoryEntry]:
        with self.database.session() as conn:
            return history(
                conn,
                self._period(year, month, from_date, to_date, last, all_time),
                limit=limit,
            )

    def temporal(
        self,
        *,
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> Temporal:
        with self.database.session() as conn:
            return temporal(conn, self._period(year, month, from_date, to_date, last, all_time))

    def advanced(
        self,
        *,
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> Advanced:
        with self.database.session() as conn:
            return advanced(conn, self._period(year, month, from_date, to_date, last, all_time))

    def genre_report(
        self,
        *,
        limit: int = 10,
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> GenreReport:
        with self.database.session() as conn:
            return genres(
                conn,
                self._period(year, month, from_date, to_date, last, all_time),
                limit=limit,
            )

    def export(
        self,
        dataset: str,
        *,
        format: str = "csv",
        output: str | Path | None = None,
        top: int | None = None,
        by: str = "time",
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> ExportResult:
        """Export a dataset. ``format`` is ``csv``, ``json``, or ``parquet``."""

        return export_dataset(
            self.database,
            dataset,
            self._period(year, month, from_date, to_date, last, all_time),
            fmt=format,
            output=Path(output) if output is not None else None,
            top=top,
            by=by,
        )

    def generate_report(
        self,
        *,
        output: str | Path,
        theme: str | None = None,
        year: int | None = None,
        month: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        last: str | None = None,
        all_time: bool = False,
    ) -> Path:
        """Write a self-contained HTML report. This does not open a browser."""

        from unwrapped.reporting.generator import generate_report

        return generate_report(
            self.database,
            self._period(year, month, from_date, to_date, last, all_time),
            output=Path(output),
            theme=theme or self.settings.report_theme,
        )

    def sync(self, *, enrich: bool = True) -> SyncResult:
        """Fetch the Spotify recently-played window and top-item snapshots."""

        return run_sync(self.database, self.settings, self.credentials, enrich=enrich)

    def _period(
        self,
        year: int | None,
        month: str | None,
        from_date: str | None,
        to_date: str | None,
        last: str | None,
        all_time: bool,
    ) -> ResolvedPeriod:
        return resolve_period(
            self.settings.timezone,
            year=year,
            month=month,
            from_date=from_date,
            to_date=to_date,
            last=last,
            all_time=all_time,
        )
