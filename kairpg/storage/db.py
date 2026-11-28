"""SQLite foundation: connection setup, numbered SQL migrations, backups.

Conventions:
- one shared database file (`kai.db`), tables scoped by foreign keys;
- WAL journal, foreign keys ON, autocommit mode with an explicit
  `transaction()` helper so callers control commit boundaries;
- migrations are `NNNN_name.sql` files applied in order, one transaction
  each, tracked in `PRAGMA user_version`;
- a backup copy of the database is taken before the first migration that
  changes an existing (non-empty) database.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class MigrationError(RuntimeError):
    pass


def _split_statements(sql: str) -> Iterator[str]:
    """Split a SQL script into complete statements (comment/semicolon aware)."""
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        # a buffer that is only comments is never "complete"; wait for real SQL
        if sqlite3.complete_statement(buf) and buf.strip().strip("-").strip() != "":
            yield buf
            buf = ""
    if buf.strip():
        if sqlite3.complete_statement(buf):
            yield buf
        else:
            raise MigrationError(f"unterminated SQL statement: {buf.strip()[:80]!r}")


def migration_files(migrations_dir: Path) -> list[tuple[int, Path]]:
    """Numbered migration files, validated: 4-digit prefix, sequential from 1."""
    found: dict[int, Path] = {}
    for path in sorted(migrations_dir.glob("*.sql")):
        prefix = path.name.split("_", 1)[0]
        if not (len(prefix) == 4 and prefix.isdigit()):
            raise MigrationError(f"migration {path.name} needs a 4-digit number prefix")
        num = int(prefix)
        if num in found:
            raise MigrationError(f"duplicate migration number {num:04d}")
        found[num] = path
    for expected in range(1, len(found) + 1):
        if expected not in found:
            raise MigrationError(f"migrations must be sequential; missing {expected:04d}")
    return sorted(found.items())


def current_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _backup_database(conn: sqlite3.Connection, db_path: Path, version: int) -> Path:
    """Online backup via the SQLite backup API (WAL-safe, unlike a file copy)."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = db_path.with_name(f"{db_path.name}.bak-v{version}-{stamp}.db")
    target = sqlite3.connect(dest)
    try:
        with target:
            conn.backup(target)
    finally:
        target.close()
    return dest


def migrate(
    conn: sqlite3.Connection,
    *,
    migrations_dir: Path = MIGRATIONS_DIR,
    db_path: Path | None = None,
    backup: bool = True,
) -> list[int]:
    """Apply pending migrations; returns the version numbers applied."""
    files = migration_files(migrations_dir)
    version = current_version(conn)
    if version > len(files):
        raise MigrationError(
            f"database schema v{version} is newer than available migrations ({len(files)})"
        )
    pending = [(num, path) for num, path in files if num > version]
    if not pending:
        return []
    if backup and version > 0 and db_path is not None and db_path.is_file():
        _backup_database(conn, db_path, version)
    applied: list[int] = []
    for num, path in pending:
        sql = path.read_text(encoding="utf-8")
        try:
            conn.execute("BEGIN")
            for statement in _split_statements(sql):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {num}")
            conn.execute("COMMIT")
        except sqlite3.Error:
            conn.execute("ROLLBACK")
            raise MigrationError(f"migration {path.name} failed (rolled back)")
        applied.append(num)
    return applied


def open_database(
    path: Path,
    *,
    migrations_dir: Path = MIGRATIONS_DIR,
    backup: bool = True,
) -> sqlite3.Connection:
    """Open (creating if needed) the application database, migrated to head."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    # Cross-thread use is deliberate: the story generation worker commits on a
    # QThreadPool thread. All writes serialize on the ConversationService lock;
    # WAL keeps UI reads concurrent.
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None  # we manage transactions explicitly
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    migrate(conn, migrations_dir=migrations_dir, db_path=path, backup=backup)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Explicit transaction: COMMIT on success, ROLLBACK on any exception."""
    conn.execute("BEGIN")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
