"""Import Spotify streaming history into the local database."""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from unwrapped.exceptions import HistoryImportError
from unwrapped.providers.spotify.history import ParsedPlay, parse_history_text
from unwrapped.services.archive import iter_sources
from unwrapped.services.results import ImportResult
from unwrapped.storage.database import Database
from unwrapped.storage.repository import Repository

log = logging.getLogger(__name__)
Progress = Callable[[str], None]


def import_history(
    database: Database,
    path: Path,
    *,
    dry_run: bool = False,
    progress: Progress | None = None,
) -> ImportResult:
    """Import a JSON file, a directory, or a zip archive.

    Importing the same bytes again does not add plays. Overlapping exports keep
    the highest number of identical plays seen in one file, so repeated listens
    stay and duplicated exports do not inflate totals.
    """

    sources = list(iter_sources(path))
    result = ImportResult(dry_run=dry_run)
    errors: list[str] = []
    tally: dict[str, int] = defaultdict(int)
    single_file = path.is_file() and path.suffix.lower() != ".zip"
    with database.session() as conn:
        repo = Repository(conn)
        account_id = repo.ensure_local_account()
        for source in sources:
            if progress is not None:
                progress(source.label)
            if repo.completed_batch(source.digest):
                result.files_skipped += 1
                result.messages.append(f"Skipped {source.label}: already imported.")
                continue
            try:
                outcome = parse_history_text(source.text, label=source.label)
            except HistoryImportError as exc:
                errors.append(str(exc))
                continue
            if not outcome.plays:
                if single_file:
                    errors.append(
                        f"{source.label} is not Spotify streaming history. "
                        "Use an extended-history JSON file or the export zip."
                    )
                else:
                    result.files_skipped += 1
                continue
            grouped: dict[str, list[ParsedPlay]] = defaultdict(list)
            for play in outcome.plays:
                grouped[play.source_type].append(play)
            inserted = 0
            skipped = 0
            now = datetime.now(UTC)
            batch_id = str(uuid.uuid4())
            try:
                repo.begin()
                for source_type, plays in grouped.items():
                    added, duplicate = repo.stage_plays(
                        plays,
                        account_id=account_id,
                        batch_id=None if dry_run else batch_id,
                        sync_run_id=None,
                        now=now,
                        extra_counts=tally if dry_run else None,
                        write=not dry_run,
                    )
                    inserted += added
                    skipped += duplicate
                    _ = source_type
                if not dry_run:
                    repo.insert_batch(
                        batch_id=batch_id,
                        label=source.label,
                        digest=source.digest,
                        kind=source.kind,
                        read=len(outcome.plays) + outcome.invalid,
                        inserted=inserted,
                        skipped=skipped + outcome.invalid,
                        now=now,
                    )
                    repo.commit()
                else:
                    repo.rollback()
            except Exception as exc:
                repo.rollback()
                log.exception("Import failed for %s", source.label)
                errors.append(f"Could not import {source.label}: {exc}")
                continue
            result.files_read += 1
            result.records_read += len(outcome.plays) + outcome.invalid
            result.records_inserted += inserted
            result.records_duplicate += skipped
            result.records_invalid += outcome.invalid
            if any(play.long_playback for play in outcome.plays):
                result.messages.append(
                    f"{source.label} contains a record longer than 12 hours. It was kept as reported."
                )
        if not dry_run and result.files_read:
            repo.reconcile()
    if errors:
        summary = _summary(result)
        detail = " ".join(errors)
        raise HistoryImportError(f"{detail} {summary}".strip(), result=result)
    already = any("already imported" in message for message in result.messages)
    if result.files_read == 0 and not already:
        raise HistoryImportError(
            "No Spotify streaming history was found. Extended history files are "
            "usually named Streaming_History_Audio. Request it from Spotify account privacy.",
            result=result,
        )
    return result


def _summary(result: ImportResult) -> str:
    return f"Imported {result.records_inserted} plays from {result.files_read} files before the error."
