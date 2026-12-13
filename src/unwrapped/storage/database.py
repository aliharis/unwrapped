"""DuckDB connection, migrations, and single-writer recovery."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

import duckdb

from unwrapped.exceptions import DatabaseError

MIGRATION_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name VARCHAR NOT NULL,
    applied_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT current_timestamp
)
"""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


def _statements(sql: str) -> list[str]:
    """Split a migration script. Migration files do not contain semicolons in literals."""

    return [part.strip() for part in sql.split(";") if part.strip()]


def load_migrations() -> list[Migration]:
    root = files("unwrapped.storage") / "migrations"
    found: list[Migration] = []
    for path in sorted(root.iterdir(), key=lambda item: item.name):
        name = path.name
        if not name.endswith(".sql"):
            continue
        version_text = name.split("_", 1)[0]
        if not version_text.isdigit():
            raise DatabaseError(f"Migration {name} must start with a numeric version.")
        found.append(Migration(int(version_text), name, path.read_text(encoding="utf-8")))
    if not found:
        raise DatabaseError("No database migrations are packaged with Unwrapped.")
    return found


def apply_migrations(
    conn: duckdb.DuckDBPyConnection,
    migrations: list[Migration] | None = None,
) -> None:
    conn.execute(MIGRATION_TABLE)
    applied = {int(row[0]) for row in conn.execute("SELECT version FROM schema_migrations").fetchall()}
    for migration in migrations if migrations is not None else load_migrations():
        if migration.version in applied:
            continue
        conn.execute("BEGIN TRANSACTION")
        try:
            for statement in _statements(migration.sql):
                conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                [migration.version, migration.name],
            )
            conn.execute("COMMIT")
        except Exception as exc:
            conn.execute("ROLLBACK")
            raise DatabaseError(f"Could not apply database migration {migration.name}: {exc}") from exc


class Database:
    """Open the local analytical database, migrating it on connect."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> duckdb.DuckDBPyConnection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        last_error: Exception | None = None
        for attempt in range(5):
            try:
                conn = duckdb.connect(str(self.path))
            except duckdb.Error as exc:
                last_error = exc
                time.sleep(0.1 * (attempt + 1))
                continue
            try:
                apply_migrations(conn)
            except Exception:
                conn.close()
                raise
            return conn
        raise DatabaseError(
            "The database is in use by another Unwrapped process, or it could not "
            f"be opened at {self.path}. Wait for the other command to finish and retry. "
            f"Details: {last_error}"
        )

    @contextmanager
    def session(self) -> Iterator[duckdb.DuckDBPyConnection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    def schema_version(self) -> int:
        with self.session() as conn:
            row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
        if row is None:
            return 0
        return int(row[0])
