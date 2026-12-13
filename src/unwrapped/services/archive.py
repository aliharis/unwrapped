"""Read JSON from a file, directory, or zip archive without unpacking to disk."""

from __future__ import annotations

import hashlib
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from unwrapped.constants import (
    MAX_ARCHIVE_BYTES,
    MAX_COMPRESSION_RATIO,
    MAX_MEMBER_BYTES,
    MAX_ZIP_MEMBERS,
)
from unwrapped.exceptions import HistoryImportError

_DRIVE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True)
class HistorySource:
    label: str
    kind: str
    digest: str
    text: str


def iter_sources(path: Path) -> Iterator[HistorySource]:
    if not path.exists():
        raise HistoryImportError(f"Nothing found at {path}. Pass a JSON file, a directory, or a Spotify export zip.")
    if path.is_dir():
        yield from _iter_directory(path)
        return
    if path.suffix.lower() == ".zip":
        yield from _iter_zip(path)
        return
    if path.is_file():
        yield _read_file(path, kind="file")
        return
    raise HistoryImportError(f"{path} is not a file or directory Unwrapped can import.")


def _iter_directory(root: Path) -> Iterator[HistorySource]:
    files = sorted(
        (item for item in root.rglob("*") if item.is_file() and not item.is_symlink()),
        key=lambda item: item.as_posix().lower(),
    )
    if not files:
        raise HistoryImportError(f"{root} does not contain any files.")
    found = False
    for item in files:
        if item.suffix.lower() != ".json":
            continue
        found = True
        yield _read_file(item, kind="file")
    if not found:
        raise HistoryImportError(
            f"{root} does not contain JSON files. Unzip the Spotify export or pass the zip itself."
        )


def _read_file(path: Path, *, kind: str) -> HistorySource:
    size = path.stat().st_size
    if size > MAX_MEMBER_BYTES:
        raise HistoryImportError(f"{path.name} is larger than the {MAX_MEMBER_BYTES // (1024 * 1024)} MB import limit.")
    data = path.read_bytes()
    return HistorySource(
        label=str(path),
        kind=kind,
        digest=hashlib.sha256(data).hexdigest(),
        text=_decode(data, path.name),
    )


def _iter_zip(path: Path) -> Iterator[HistorySource]:
    if not zipfile.is_zipfile(path):
        raise HistoryImportError(f"{path} is not a zip archive.")
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise HistoryImportError(f"Could not open {path.name}: the zip archive is damaged.") from exc
    with archive:
        members = [info for info in archive.infolist() if not info.is_dir()]
        if len(members) > MAX_ZIP_MEMBERS:
            raise HistoryImportError(f"{path.name} has too many files. Refusing to read more than {MAX_ZIP_MEMBERS}.")
        total = 0
        for info in members:
            _assert_safe_name(info.filename)
            if info.file_size < 0:
                raise HistoryImportError(f"Unsafe archive entry {info.filename!r}.")
            total += info.file_size
            if total > MAX_ARCHIVE_BYTES:
                raise HistoryImportError(f"{path.name} expands beyond the {MAX_ARCHIVE_BYTES // (1024**3)} GB limit.")
            if (
                info.compress_size > 0
                and info.file_size > 1_000_000
                and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO
            ):
                raise HistoryImportError(
                    f"{info.filename} looks like a zip bomb and was not read. Export the history again from Spotify."
                )
            if not info.filename.lower().endswith(".json"):
                continue
            if info.file_size > MAX_MEMBER_BYTES:
                raise HistoryImportError(
                    f"{info.filename} exceeds the {MAX_MEMBER_BYTES // (1024 * 1024)} MB import limit."
                )
            payload = _read_member(archive, info)
            yield HistorySource(
                label=f"{path.name}!{info.filename}",
                kind="zip_member",
                digest=hashlib.sha256(payload).hexdigest(),
                text=_decode(payload, info.filename),
            )


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    chunks: list[bytes] = []
    total = 0
    try:
        handle = archive.open(info, "r")
    except zipfile.BadZipFile as exc:
        raise HistoryImportError(f"Could not read {info.filename} from the archive.") from exc
    with handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            total += len(block)
            if total > MAX_MEMBER_BYTES:
                raise HistoryImportError(f"{info.filename} expanded beyond the import limit and was stopped.")
            chunks.append(block)
    return b"".join(chunks)


def _assert_safe_name(name: str) -> None:
    if not name or name.startswith(("/", "\\")) or _DRIVE.match(name):
        raise HistoryImportError(f"Refusing to read unsafe archive path {name!r}.")
    parts = re.split(r"[\\/]", name)
    if any(part in {"", ".", ".."} and part == ".." for part in parts) or ".." in parts:
        raise HistoryImportError(f"Refusing to read unsafe archive path {name!r}.")


def _decode(data: bytes, label: str) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HistoryImportError(f"{label} is not UTF-8. Spotify history exports are UTF-8 JSON.") from exc
