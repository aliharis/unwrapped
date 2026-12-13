"""Structured results returned by services and the public library."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ImportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    files_read: int = 0
    files_skipped: int = 0
    records_read: int = 0
    records_inserted: int = 0
    records_duplicate: int = 0
    records_invalid: int = 0
    dry_run: bool = False
    messages: list[str] = Field(default_factory=list)


class SyncResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    events_added: int = 0
    cursor_after: str | None = None
    coverage_gap: bool = False
    playlists: int = 0
    enriched: int = 0
    message: str = ""


class ExportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: str
    format: str
    paths: list[str]
    rows: int


class DoctorCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    status: str
    detail: str
